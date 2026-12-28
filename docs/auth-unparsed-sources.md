# Unparseable login sources: can they occur, and does exempting them create a bypass?

Follow-up to the auth work in #51 (source throttle) and #58 (verification outside the row lock). Analysis only; no operational threshold was added and no new lockout policy was activated.

## Where the source comes from
`throttle.source_of(peer, x_forwarded_for)`: `peer` is `request.client.host`, set by the server from the TCP connection. `X-Forwarded-For` is read only when the peer is inside `PHARMACORTEX_TRUSTED_PROXIES`, from the right, and a malformed entry stops the walk at the last good hop, so a header can never turn a parseable peer into an unparseable one. `UNPARSED` is returned only when the peer itself is not an IP address.

## When can the peer be unparseable?
| Situation | Possible? |
|---|---|
| Direct TCP, supported dev/loopback or container setup | No: the peer is an IP address |
| A remote client forging headers | No: it cannot change the TCP peer, and a forged `X-Forwarded-For` is ignored unless the peer is a trusted proxy, and even then an unparsable entry yields the last good hop |
| Unix-domain-socket deployment (not documented or tested here) | Yes: `request.client` has no IP |
| uvicorn `--proxy-headers` rewriting the client (the container image sets `--forwarded-allow-ips 127.0.0.1`) | Only for a connection whose peer is 127.0.0.1 inside the container and which sends a non-IP forwarded value: a local process, not a remote client |
| Test client | Yes (`testclient`) |

## What the exemption does
Per-source failure throttling is skipped for `UNPARSED` (one shared bucket would lock everyone out together), and since #58 the per-source in-flight verification cap is skipped too; the global verifier bound still applies. **Per-account lockout (5 failures per 15 minutes) and one Argon2 verification per attempt are unchanged**, so an exempt source can still not guess passwords faster than the account lockout and the global verifier bound allow. It can, however, spread guesses over many accounts without a source budget. That is only reachable by a local process or in a Unix-socket deployment, where the operator already controls who can connect.

## Conclusion
No remote bypass was found and no code change is proposed. If a Unix-socket deployment is ever supported, the operator should authenticate the proxy and pass a real client address through a trusted-proxy header; `PHARMACORTEX_TRUSTED_PROXIES` already supports that. A per-account-and-source lockout policy remains an owner decision and was not activated.

Pinned by `tests/test_auth_unparsed_sources.py`.

## Verification of the uvicorn statement
The uvicorn row above was checked against the installed uvicorn's own `ProxyHeadersMiddleware` (tests `test_a_remote_peer_cannot_make_uvicorn_report_a_non_ip_client` and `test_only_a_local_trusted_peer_can_produce_a_non_ip_client_through_uvicorn`): a forwarded header from an untrusted peer is ignored; from the trusted local peer 127.0.0.1 a non-IP forwarded value does become the client string and maps to the shared exempt source. That requires a process on the same host as the server, so it is local configuration or local access, not a remote bypass. The tests describe the behaviour of the uvicorn version installed here; they would catch a change in that behaviour on upgrade.
