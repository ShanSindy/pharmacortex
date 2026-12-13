"""Operator CLI: python -m pharmacortex.cli <seed|create-user|train-model>   (passwords never echoed from argv; read from env or prompt)"""
from __future__ import annotations

import argparse
import getpass
import json
import os

from sqlalchemy import select

from .api import db, repo, security
from .api import models as m
from .synth import generate


def seed(args: argparse.Namespace) -> None:
    ds = generate(seed=args.seed, n_meds=args.meds, days=args.days, slow_movers=args.slow_movers)
    with db.session() as s:
        counts = repo.import_dataset(s, ds)
        s.commit()
    print("imported", counts)


def create_user(args: argparse.Namespace) -> None:
    pw = os.environ.get("PHARMACORTEX_NEW_PASSWORD") or getpass.getpass("password: ")
    with db.session() as s:
        if s.scalar(select(m.User).where(m.User.username == args.username)):
            raise SystemExit("user exists")
        s.add(m.User(username=args.username, password_hash=security.hash_password(pw), role=args.role))
        s.commit()
    print("created", args.username, args.role)


def train_model(args: argparse.Namespace) -> None:
    from . import lifecycle
    seeds = [int(x) for x in args.seeds.split(",")]
    cfg = lifecycle.train_router([generate(seed=sd, n_meds=30, days=730, slow_movers=6) for sd in seeds], seeds)
    if args.out:
        with open(args.out, "w", encoding="utf8") as f:
            json.dump(cfg, f, indent=1)
    print(json.dumps({"fingerprint": cfg["fingerprint"], "metrics": cfg["metrics"]}, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(prog="pharmacortex")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("seed"); a.add_argument("--seed", type=int, default=2026); a.add_argument("--meds", type=int, default=30)
    a.add_argument("--days", type=int, default=730); a.add_argument("--slow-movers", type=int, default=6); a.set_defaults(fn=seed)
    b = sub.add_parser("create-user"); b.add_argument("username"); b.add_argument("role", choices=["viewer", "analyst", "admin"]); b.set_defaults(fn=create_user)
    c = sub.add_parser("train-model"); c.add_argument("--seeds", default="2026,11,12,13,14"); c.add_argument("--out"); c.set_defaults(fn=train_model)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
