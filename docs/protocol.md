# Device Protocol

A Looking Glass Go on the local network listens for a discovery broadcast and a command connection. There is no login on either port. Anyone who can reach the device can send the same commands, so keep it on a network you trust.

## Frame

Every message, in both directions, is one byte `0x07`, then compact JSON, then a carriage return (`0x0D`).

```json
{"cmd":"PLAY","rid":3}
```

A command that carries a value uses `msg.val`:

```json
{"cmd":"IDXS","rid":4,"msg":{"val":2}}
```

`rid` is a request counter. The device echoes the command and returns `ack`.

| Ack | Meaning |
| --- | --- |
| 0 | Accepted |
| 1 | Command text was missing |
| 2 | Unknown command |
| 3 | The command failed |
| 4 | Too few arguments |
| 5 | An argument was rejected |

`ack` 0 means the command was accepted. It does not mean a download has finished.

## Discovery

Send one UDP datagram to the broadcast address, port **8059**:

```json
{"cmd":"DISC","rid":1}
```

Wait about two seconds and collect replies. Do not scan the subnet address by address. A reply comes from the device's current IP. `msg.val` is the device name, such as `LKG-E10001`. Store devices by that name and update the IP when it changes.

An address that never answers the broadcast can still be added by hand. The server sends the same `DISC` message to that one address. If the name is already in the list, that row gets the new IP and the extra row is removed. Scan sends the same single-address check for each remembered IP the broadcast missed, then a TCP `PSHG` if there is still no name. It does not walk the subnet.

## Command Port

Connect with TCP to the device IP, port **9001**. Send one frame and read until the carriage return.

These reads are safe to poll. They do not stop playback:

| Command | What comes back |
| --- | --- |
| `PSHG` | Show mode |
| `IDXG` | Current card index |
| `PASG` | How many cards are loaded |
| `POKG` | Whether the player is ready for another command |
| `IPWG` | Wi-Fi IP |
| `RSWG` | Wi-Fi signal (RSSI) |
| `WISG` | Wi-Fi status |
| `SYSG` | One system setting. Pass the key in `msg.val`, for example `env` |

Poll those when the device is first seen, when it returns after being offline for more than an hour, or about once a day. A person can also refresh them from the device page.

`INFO` is not part of that poll. It quits the player and opens an info page on the Go's own panel. That page shows Wi-Fi connection, MAC, IP, RSSI, firmware, disk usage, and the current and next-boot environment. The TCP reply is only an ack. Those values are drawn on the panel and are not returned to the server. Send `INFO` only after a person confirms it.

Do not send these unless you mean to change the device:

- `REBO` reboots the device. Playback stops and the Go starts again. Send it only after a person confirms it.
- `SHUT` shuts down
- `FRST` factory reset
- `SSID`, `PASS`, `WIFC`, and the other `WI*` writes change Wi-Fi
- `RAUC` and `UPOS` start a firmware update
- `MMTS` sets a cloud token

Playback commands:

| Command | Effect |
| --- | --- |
| `PLAY` | Play |
| `PAUS` | Pause |
| `PLPA` | Toggle play and pause |
| `NEXT` | Next card |
| `PREV` | Previous card |
| `IDXS` | Seek. `msg.val` is the card index. Index 0 is a real seek |

`PLOD` reloads a playlist from a path. Index 0 on `PLOD` means "start over", which is why seek uses `IDXS` instead.

The first play, pause, next, or previous after the Go has been in a show can leave the show without moving the playlist. Send the command again if that happens.

## Publishing

Files reach the Go through `GETM`. The names, the deck, and when a sidecar is sent are in [getm.md](getm.md). The deck itself is in [playlists.md](playlists.md).
