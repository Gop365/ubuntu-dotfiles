# ak820-linux-lifeline

Keeps Microdia 2.4G USB dongles from disconnecting on Linux. Those dongles
come with the Ajazz AK820 Pro and a few other budget keyboards, and they all
share the same problem: they work fine on Windows and stall at random on
Linux.

## What is actually going on

The dongle shows up as a composite HID device with several interfaces, and a
couple of them are vendor specific. When Windows enumerates the device it
opens those interfaces and keeps reading from them, so the host always has an
interrupt IN transfer pending. Linux only submits those transfers on
interfaces that something has already opened. Nothing opens the vendor ones,
the host stops asking, and the 2.4G link slowly falls asleep. What you notice
is the keyboard freezing for a second, or the whole device disconnecting until
you plug it back in.

## The fix

This daemon finds the vendor interfaces, opens them and keeps reading from
them. The open is what makes the kernel keep the interrupt IN transfers
running, the reads just drain what comes back. Nothing is written to the
device and no setting is changed, the link is simply kept warm. That is why it
can just sit in the background without doing anything visible most of the
time.

## Trying it out

Python 3 is required. It is already installed on basically every distro.

```
git clone https://codeberg.org/imanubdesigner/ak820-linux-lifeline.git
cd ak820-linux-lifeline
sudo python3 ak820-linux-lifeline.py
```

![Terminal output of ak820-linux-lifeline on startup](assets/img/ak820_linux_lifeline.webp)

This is what you should see when it starts: the daemon finds the two vendor
interfaces and opens them. From that point on it just sits there and keeps the
link warm.

By default it looks for `0c45:fdfd`, which is what the AK820 Pro dongle
reports. It rescans every few seconds, so it also picks the device up when it
is plugged in later, or after it re-enumerates. To watch a different dongle:

```
sudo python3 ak820-linux-lifeline.py -v VENDOR -d DEVICE
```

For every option:

```
python3 ak820-linux-lifeline.py --help
```

By default it says little: one line at startup, and one each time it opens or
loses an interface. Add `--debug` if you want to see the raw reports coming
off the device, or `--quiet` to keep it to warnings and errors.

## Installing as a service

```
sudo ./install
```

The installer copies the daemon to `/usr/local/bin` and the unit to
`/etc/systemd/system`, then enables and starts it. It starts again on every
boot.

If `install` and `uninstall` are not executable (this can happen when you
download a zip instead of cloning the repo), make them executable once:

```
chmod +x install uninstall
```

To remove everything:

```
sudo ./uninstall
```

## Other dongles

The problem is not specific to the AK820. Any Microdia 2.4G dongle that
exposes vendor interfaces with two endpoints can be handled the same way, just
point `-v` and `-d` at it. If a device needs a different endpoint count, `-m`
changes the threshold.

## Credits and license

This is a fork of [microdia-fix](https://github.com/goodguyartem/microdia-fix)
by Artem K. The original did the hard part, working out why the device stalls.
This fork keeps the same idea and cleans up the daemon a bit.

MIT licensed, see [LICENSE](LICENSE). The original copyright notice is kept.
