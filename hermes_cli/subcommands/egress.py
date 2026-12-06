"""``hermes egress`` subcommand parser."""

from __future__ import annotations


def build_egress_parser(subparsers) -> None:
    """Attach the ``egress`` subcommand to ``subparsers``."""
    # OUTBOUND egress firewall (iron-proxy); `hermes proxy` is the separate INBOUND
    # OAuth-aggregator reverse proxy.
    egress_parser = subparsers.add_parser(
        "egress", help="Manage the iron-proxy egress credential-injection firewall",
        description="Manage iron-proxy, the optional TLS-intercepting egress firewall "
            "that swaps proxy tokens for real API credentials before outbound "
            "requests leave a sandbox.  Disabled by default.  See: "
            "https://hermes-agent.nousresearch.com/docs/user-guide/egress/iron-proxy")

    from hermes_cli import proxy_cli as _proxy_cli
    _proxy_cli.register_cli(egress_parser)

    def _dispatch_egress(args):
        # dest='egress_command' stays disjoint from ``hermes proxy`` (dest='proxy_command').
        sub = getattr(args, "egress_command", None)
        if sub is not None and hasattr(args, "func") and args.func is not _dispatch_egress:
            return args.func(args)
        egress_parser.print_help()
        return 0

    # Python-level deny-by-default network guard (hermes_cli/egress_guard.py).
    from hermes_cli.egress_guard import cmd_egress_guard
    _esub = next(a for a in egress_parser._actions if getattr(a, "dest", None) == "egress_command")
    _esub.add_parser("list", help="Show the outbound allowlist (defaults, configured endpoints, user rules)"
                     ).set_defaults(func=cmd_egress_guard)
    for _n, _h in (("allow", "Allow outbound connections to HOST (name, *.suffix or CIDR)"),
                   ("deny", "Deny outbound connections to HOST (overrides defaults)")):
        _p = _esub.add_parser(_n, help=_h)
        _p.add_argument("host")
        _p.set_defaults(func=cmd_egress_guard)
    _lp = _esub.add_parser("log", help="Show blocked outbound attempts (egress_blocked.log)")
    _lp.add_argument("-n", "--lines", type=int, default=50)
    _lp.set_defaults(func=cmd_egress_guard)

    egress_parser.set_defaults(func=_dispatch_egress)
