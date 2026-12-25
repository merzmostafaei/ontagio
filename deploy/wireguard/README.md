# WireGuard tunnel for the Ontagio agents (optional)

**State: templates and instructions only.** No tunnel has been started and no firewall rule has been loaded, on any
machine. Only `render.py` has been run, with false keys, in the tests. Try everything on test servers first.

**Automatic key renewal, which the design describes, is NOT built.** Keys are renewed by hand (see below).

## What it is for

The agent on a client server sends its messages to Ontagio by HTTPS. That is already encrypted. The tunnel is a second
layer for this path only: the ingest port can then be closed to the internet.

- The web console never needs the tunnel. It stays on public HTTPS, port 443.
- HTTPS and the agent's token are still needed inside the tunnel. The agent refuses a plain `http://` address.
- A client reaches one address: Ontagio in the tunnel. It does not reach other clients.
- DNS, the default route and all other traffic of the client do not change.

| File | What it is |
|---|---|
| `server.conf.template`, `client.conf.template` | WireGuard settings with `{{PLACEHOLDERS}}` |
| `clients.example.json` | Example list of clients; all values are invented |
| `render.py` | Fills the templates. Makes no keys and does not touch the network |
| `firewall.nft.example` | Example rules, to check by hand |

## Before you start

- Debian or Ubuntu on both sides, and `sudo`. Keep a second SSH session open while you change a firewall.
- Choose a network that neither side uses. The examples use `10.77.0.0/24`, Ontagio at `10.77.0.1`.
- **The HTTPS proxy needs a second listener**, on `10.77.0.1:8443`, that passes only `POST /ingest` to
  `127.0.0.1:8090`. It needs a certificate for a name such as `ingest.ontagio.example`. The files for Caddy are ready in
  `deploy/server/wireguard/`; how to use them: `docs/deploy.md`, "Optional: WireGuard". The proxy must start after the tunnel, or it cannot
  open that address.
- When every agent uses the tunnel, you can refuse `/ingest` on the public port 443 in the proxy. Not before.
- Open UDP 51820 to the server, in the server's firewall and in the Hetzner Cloud firewall if you use one.

Private keys stay on the machine where they were made. Only public keys travel. The preshared key is secret and is needed
on both sides: copy it with `scp`, never by e-mail or chat.

## 1. Server

Copy this folder to the server, outside any git repository. In a root shell (`sudo -i`):

```sh
apt install wireguard
mkdir -p -m 700 /root/ontagio-wg/keys && cd /root/ontagio-wg
# put render.py, the two templates and clients.example.json here, then:
cp clients.example.json clients.json

umask 077
wg genkey > keys/server.key
wg pubkey < keys/server.key > keys/server.pub
wg genpsk > keys/example-web-1.psk          # one for each client
```

Edit `clients.json`: your endpoint, and one entry for each client with its own name and address. Remove the example
clients that you do not have. The server does not need the clients' private key files.

## 2. Client

In a root shell on the client server, with the same files in `/root/ontagio-wg`:

```sh
apt install wireguard
mkdir -p -m 700 /root/ontagio-wg/keys && cd /root/ontagio-wg
umask 077
wg genkey > keys/example-web-1.key
wg pubkey < keys/example-web-1.key > keys/example-web-1.pub
```

- Copy `example-web-1.pub` to `keys/` on the server.
- Copy `server.pub` and `example-web-1.psk` from the server to `keys/` here.
- `clients.json` here needs the `server` part and only this client's entry. Do not give a client the full list.

## 3. Start the server side

```sh
cd /root/ontagio-wg
python3 render.py clients.json out server
install -m 600 out/server.conf /etc/wireguard/wg-ontagio.conf
systemctl enable --now wg-quick@wg-ontagio
```

Then read `firewall.nft.example`, adapt it, and check it with `nft -c -f FILE` (this only checks) before `nft -f FILE`.
Rules loaded this way are gone after a restart. To keep them, include the file from `/etc/nftables.conf`, or use the
method of the firewall you already have.

## 4. Start the client side

```sh
cd /root/ontagio-wg
python3 render.py clients.json out client example-web-1
install -m 600 out/client-example-web-1.conf /etc/wireguard/wg-ontagio.conf
systemctl enable --now wg-quick@wg-ontagio
echo '10.77.0.1 ingest.ontagio.example' >> /etc/hosts
```

The line in `/etc/hosts` lets the certificate name match. Now set `"url": "https://ingest.ontagio.example:8443"` in
`agent.json` and restart the agent. Write down the old `url`: you need it to undo this.

To add another client later, repeat steps 1 and 2 for it. Then load the new server settings without breaking the
other tunnels (this needs `bash`):

```sh
python3 render.py clients.json out server
install -m 600 out/server.conf /etc/wireguard/wg-ontagio.conf
wg syncconf wg-ontagio <(wg-quick strip wg-ontagio)
```

`syncconf` does not add routes. That is no problem here: the server's own address has the mask of the whole tunnel
network, so its route already covers every client.

## 5. Check that it works

| Where | Command | Good result |
|---|---|---|
| Both | `wg show wg-ontagio latest-handshakes` | A recent time, not 0 |
| Client | `ip route get 10.77.0.1` | Goes through `wg-ontagio` |
| Client | `ip route show default` | The same as before the tunnel |
| Client | `curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://ingest.ontagio.example:8443/ingest` | `401`: reached, and refused without a token |
| Client | `curl -m 5 https://10.77.0.12:8443` (another client) | Fails |
| Another computer | `curl -m 5 https://SERVER-PUBLIC-IP:8443` | Fails |
| Another computer | Open the console in a browser | Works, without the tunnel |
| Console | The agent's "last seen" time | Moves again |

`wg show` hides private keys; `wg showconf` and the files in `/etc/wireguard` do not. Do not paste those anywhere.

## Renew a client's keys without losing data

The old and new key both work for a while. One tunnel address can belong to only one key, so the new key gets a
**new name and a new address**; `render.py` refuses to use one twice.

1. **Client:** make a new pair, `keys/example-web-1b.key` and `.pub`, as in step 2. The old tunnel keeps running.
2. **Server:** make `keys/example-web-1b.psk`, copy the new `.pub` here, and add an entry `example-web-1b` with a free
   address. Leave the old entry. Render, install and `wg syncconf`, as in step 4.
3. **Client:** copy the new `.psk` here, add the new entry to `clients.json`, and keep a way back:
   `cp -p /etc/wireguard/wg-ontagio.conf /root/ontagio-wg/old.conf`. Render `example-web-1b`, install it, and run
   `systemctl restart wg-quick@wg-ontagio`. The tunnel is down for a few seconds.
4. **Check** with the table above. If it fails, install `old.conf` again and restart: the old key still works.
5. **Server:** remove the old entry from `clients.json`, render, install and `wg syncconf`. The old key stops working.
6. Delete the old `.key`, `.pub`, `.psk`, `old.conf` and old files in `out/` on both sides.

While the tunnel is down, the agent keeps its events in its state file and tries again. It keeps the newest 5000 events
and drops older ones, so a short change loses nothing but a very long one can. Disk, CPU and memory readings from the gap
are not kept. If the gap is long, Ontagio may report the agent as silent.

**New server key:** every client needs the new `server.pub`, and one interface has only one private key, so there is no
overlap this way. Prepare the new files on every client first, then change the server and restart each client's tunnel.
The same queue covers the gap.

**If a key was stolen,** do not overlap: remove the client now (next section), then add it again with new keys.

## Remove a client

1. Server: delete its entry from `clients.json`, render, install, `wg syncconf` (step 4). Check that `wg show wg-ontagio`
   no longer lists it.
2. Ontagio console: remove the agent too. Its token is separate from the tunnel.
3. Delete its `.pub` and `.psk` on the server, and undo the client side as below.

## Undo everything

Client first, so the agent always has a way to send. The public proxy must accept `/ingest` on 443 again before this.

```sh
# client: put the old "url" back in agent.json and restart the agent, then
systemctl disable --now wg-quick@wg-ontagio
rm /etc/wireguard/wg-ontagio.conf
# delete the ingest.ontagio.example line from /etc/hosts by hand
rm -r /root/ontagio-wg

# server, after all clients
systemctl disable --now wg-quick@wg-ontagio
rm /etc/wireguard/wg-ontagio.conf
nft delete table inet ontagio_wg            # and remove it from /etc/nftables.conf if you put it there
rm -r /root/ontagio-wg
```

Then remove the proxy's listener on `10.77.0.1:8443` and close UDP 51820. `apt remove wireguard` is optional.

## Sources

[wg(8)](https://man7.org/linux/man-pages/man8/wg.8.html),
[wg-quick(8)](https://man7.org/linux/man-pages/man8/wg-quick.8.html),
[WireGuard quick start](https://www.wireguard.com/quickstart/).
