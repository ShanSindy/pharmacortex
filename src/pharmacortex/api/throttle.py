"""Per-source login-failure throttling (source identity from the verified connection; forwarding headers only from explicitly trusted proxies).

Layer added on top of the unchanged account lockout: it bounds the work and the storage one source can cause. Failures (any kind: unknown user, wrong password,
inactive, locked) are counted per source in `auth_throttle` with one atomic upsert in its own short transaction, so concurrent failures are all counted and a
failed request's rollback cannot lose them. A source over the limit is refused with 429 BEFORE any password hashing or account lookup, so the answer does not
depend on the username (no account oracle) and a blocked source costs one indexed read. Storage is bounded: rows exist only for sources with failures, expired
rows are deleted opportunistically (a bounded batch per failure), and above MAX_ROWS the oldest unblocked row is evicted to make room (blocked rows are never evicted).

Not claimed: this does not stop a distributed attack from many sources, a shared network (one NAT address) shares its budget, and the account lockout is
unchanged, so an account can still be locked by someone who knows its name (changing that is a policy decision, see docs/threat-model.md)."""
from __future__ import annotations

import datetime as dt
import ipaddress
import os
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.orm import Session

from . import db

UNPARSED = "unparsed"        # peers that are not IP addresses (Unix socket, test client): never throttled, because one bucket would block everyone together


@dataclass(frozen=True)
class ThrottleConfig:
    max_failures: int = 20          # failures per source inside one window before the source is blocked (configurable assumption, not a standard)
    window_minutes: int = 15
    block_minutes: int = 15
    max_rows: int = 100_000         # storage bound (a row is about 100 bytes); beyond it the oldest unblocked row is evicted
    cleanup_batch: int = 100

    def validate(self) -> None:
        for name, v in vars(self).items():
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise ValueError(f"{name} must be a positive integer")


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return default if raw is None else int(raw)


def config() -> ThrottleConfig:
    d = ThrottleConfig()
    c = ThrottleConfig(max_failures=_int_env("PHARMACORTEX_AUTH_SOURCE_MAX_FAILURES", d.max_failures), window_minutes=_int_env("PHARMACORTEX_AUTH_SOURCE_WINDOW_MINUTES", d.window_minutes),
                       block_minutes=_int_env("PHARMACORTEX_AUTH_SOURCE_BLOCK_MINUTES", d.block_minutes), max_rows=_int_env("PHARMACORTEX_AUTH_THROTTLE_MAX_ROWS", d.max_rows))
    c.validate()
    return c


@lru_cache
def trusted_proxies() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """PHARMACORTEX_TRUSTED_PROXIES: comma-separated addresses or networks of reverse proxies whose X-Forwarded-For may be believed. Default: none."""
    raw = os.environ.get("PHARMACORTEX_TRUSTED_PROXIES", "")
    return tuple(ipaddress.ip_network(p.strip(), strict=False) for p in raw.split(",") if p.strip())


def normalize(host: str | None) -> str:
    """Canonical key for one source: IPv4-mapped IPv6 becomes IPv4; an IPv6 address is reduced to its /64 (one subscriber typically holds a whole /64, so
    rotating the low 64 bits must not buy a fresh budget); anything that is not an IP address shares one bucket."""
    try:
        ip = ipaddress.ip_address((host or "").strip())
    except ValueError:
        return UNPARSED
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def source_of(peer: str | None, forwarded_for: str | None, trusted: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] | None = None) -> str:
    """The source to throttle. The TCP peer is authoritative. Only when the peer itself is a trusted proxy is X-Forwarded-For read, from the right: entries
    added by trusted proxies are skipped and the first untrusted address is the client. Anything unparsable stops the walk and the last good hop is used,
    so a client cannot choose its own identity by forging the header (it can only append entries to the left of what the trusted proxy adds)."""
    nets = trusted_proxies() if trusted is None else trusted

    def is_trusted(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        return any(addr in n for n in nets)
    try:
        hop = ipaddress.ip_address((peer or "").strip())
    except ValueError:
        return UNPARSED
    if isinstance(hop, ipaddress.IPv6Address) and hop.ipv4_mapped is not None:
        hop = hop.ipv4_mapped
    if not nets or not is_trusted(hop) or not forwarded_for:
        return normalize(str(hop))
    for entry in reversed([e.strip() for e in forwarded_for.split(",")][-20:]):      # bounded walk
        try:
            nxt = ipaddress.ip_address(entry)
        except ValueError:
            break
        if isinstance(nxt, ipaddress.IPv6Address) and nxt.ipv4_mapped is not None:
            nxt = nxt.ipv4_mapped
        hop = nxt
        if not is_trusted(nxt):
            break
    return normalize(str(hop))


def retry_after(source: str, now: dt.datetime | None = None) -> int | None:
    """Seconds until the source may try again, or None when it is not blocked. One indexed read in its own session."""
    if source == UNPARSED:
        return None
    now = now or dt.datetime.now(dt.UTC)
    with db.session() as s:
        until = s.execute(text("select blocked_until from auth_throttle where source = :src and blocked_until > :now"), {"src": source, "now": now}).scalar()
    return None if until is None else max(1, int((until - now).total_seconds()) + 1)


def record_failure(source: str, now: dt.datetime | None = None, cfg: ThrottleConfig | None = None) -> bool:
    """Count one failure atomically (own transaction). Returns True only for the failure that starts a block (so it is audited once)."""
    if source == UNPARSED:
        return False
    cfg, now = cfg or config(), now or dt.datetime.now(dt.UTC)
    window = dt.timedelta(minutes=cfg.window_minutes)
    with db.session() as s:
        _cleanup(s, now, cfg, keep=source)
        key = source
        if s.execute(text("select 1 from auth_throttle where source = :s"), {"s": source}).first() is None \
                and s.execute(text("select count(*) from auth_throttle")).scalar_one() >= cfg.max_rows:
            s.execute(text("delete from auth_throttle where source in (select source from auth_throttle where blocked_until is null or blocked_until < :now "
                           "order by window_start, source limit 1 for update skip locked)"), {"now": now})
        row = s.execute(text("""
            insert into auth_throttle (source, failures, window_start, blocked_until) values (:s, 1, :now, case when cast(:max as integer) <= 1 then :now + make_interval(mins => :block) end)
            on conflict (source) do update set
              failures = case when auth_throttle.window_start <= :expired then 1 else auth_throttle.failures + 1 end,
              window_start = case when auth_throttle.window_start <= :expired then :now else auth_throttle.window_start end,
              blocked_until = case when (case when auth_throttle.window_start <= :expired then 1 else auth_throttle.failures + 1 end) >= :max
                                   then :now + make_interval(mins => :block) else auth_throttle.blocked_until end
            returning failures, blocked_until
        """), {"s": key, "now": now, "expired": now - window, "max": cfg.max_failures, "block": cfg.block_minutes}).one()
        s.commit()
    return row.failures == cfg.max_failures


def _cleanup(s: Session, now: dt.datetime, cfg: ThrottleConfig, keep: str) -> None:
    """Delete a bounded batch of rows whose window ended long ago and that are not blocked. Rows locked by a concurrent call are skipped (no deadlock) and
    the caller's own source is never touched here."""
    s.execute(text("""
        delete from auth_throttle where source in (
          select source from auth_throttle where window_start < :old and (blocked_until is null or blocked_until < :now) and source <> :keep
          order by window_start, source limit :n for update skip locked)
    """), {"old": now - 2 * dt.timedelta(minutes=cfg.window_minutes), "now": now, "n": cfg.cleanup_batch, "keep": keep})
