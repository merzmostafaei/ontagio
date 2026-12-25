#!/bin/sh
# firewall.sh show | try | keep | off      as root, ON THE SERVER.
#   show  print the rules, change nothing
#   try   load them for 3 minutes; then they go away by themselves, so a mistake cannot lock you out
#   keep  you could open a NEW SSH connection: keep them, also after a restart
#   off   remove them
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
KEPT=$SERVER/firewall.nft
TRY=$SERVER/firewall.nft.try
UNDO=ontagio-firewall-undo

rules() {
    v4='' v6=''
    for a in $(setting ADMIN_ADDRESSES); do
        case "$(kind_of "$a")" in
            4) v4="$v4${v4:+, }$a" ;;
            6) v6="$v6${v6:+, }$a" ;;
            *) die "ADMIN_ADDRESSES: $a is not an address, or it is everybody, or only an example" ;;
        esac
    done
    [ -n "$v4$v6" ] || die "server.env: ADMIN_ADDRESSES is empty; SSH would be closed for everybody"
    cat <<NFT
# Written by firewall.sh from server.env. Only this table is ours; other tables are not touched.
table inet ontagio_fw
delete table inet ontagio_fw
table inet ontagio_fw {
    chain input {
        type filter hook input priority filter; policy drop;
        ct state established,related accept
        ct state invalid drop
        iif "lo" accept
        meta l4proto { icmp, ipv6-icmp } accept
        udp sport 67 udp dport 68 accept
        udp sport 547 udp dport 546 accept
        tcp dport { 80, 443 } accept
NFT
    [ -z "$v4" ] || echo "        ip saddr { $v4 } tcp dport 22 accept"
    [ -z "$v6" ] || echo "        ip6 saddr { $v6 } tcp dport 22 accept"
    case "$(setting WIREGUARD)" in
        yes) echo '        udp dport 51820 accept'
             echo '        iifname "wg-ontagio" ip daddr 10.77.0.1 tcp dport 8443 accept' ;;
        no|'') ;;
        *) die "server.env: WIREGUARD must be yes or no" ;;
    esac
    printf '    }\n}\n'
}

case "${1:-}" in
    show) rules ;;
    try)
        rules > "$TRY.new"
        nft -c -f "$TRY.new" || die "nft refuses the rules. Nothing was changed."
        systemctl stop "$UNDO.timer" 2> /dev/null || :
        mv "$TRY.new" "$TRY"
        # First the way back, then the change.
        systemd-run --quiet --collect --on-active=3min --unit="$UNDO" "$HERE/firewall.sh" undo
        nft -f "$TRY"
        say "loaded for 3 minutes. Keep this window. Open a NEW SSH connection, and there run: firewall.sh keep" ;;
    keep)
        [ -f "$TRY" ] && nft list table inet ontagio_fw > /dev/null || die "nothing is on trial. Run: firewall.sh try"
        systemctl stop "$UNDO.timer"
        mv "$TRY" "$KEPT"
        systemctl enable ontagio-firewall.service
        say "kept, also after a restart" ;;
    undo)                               # started by the timer
        [ -f "$TRY" ] || exit 0
        if [ -f "$KEPT" ]; then nft -f "$KEPT"; else nft delete table inet ontagio_fw; fi
        rm -f -- "${TRY:?}"
        say "the trial is over; the rules from before are back" ;;
    off)
        systemctl stop "$UNDO.timer" 2> /dev/null || :
        systemctl disable ontagio-firewall.service
        rm -f -- "${TRY:?}"
        [ ! -f "$KEPT" ] || mv "$KEPT" "$KEPT.off"
        nft delete table inet ontagio_fw 2> /dev/null || :
        say "removed. Now only the Hetzner Cloud firewall protects this server." ;;
    *) die "usage: firewall.sh show | try | keep | off" ;;
esac
