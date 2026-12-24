# Deployment

How to set up aiwe on a Linux server: what root prepares, what the user `aiwe` installs, and how to reach
the app from other devices. The commands are those of Ubuntu 26.04.

## Accounts

aiwe runs under an ordinary user of its own, `aiwe`, never as root. An agent may do anything its account
may: as root, one wrong command of an agent could break the whole server. Claude Code also refuses to start
as root in the mode aiwe runs it in.

Give every other app of the server a user of its own too. An agent then cannot read or change the data of
another app, and a break-in into another app does not reach the logins of Claude and Codex or the projects
of aiwe.

## As root

Root prepares the server. It installs nothing of aiwe.

1. Install the programs aiwe needs. With `poppler-utils` agents read PDF files.

   ```sh
   apt update
   apt install -y git curl poppler-utils
   ```

2. Install uv, once for all users of the server. Each user still keeps the apps uv installs in their own
   home folder. To update uv, run the same command again.

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="/usr/local/bin" sh
   ```

3. Create the user `aiwe`. It needs no `sudo`. Close its home folder: on some systems every user of the
   server may read it.

   ```sh
   useradd -m -s /bin/bash aiwe
   chmod 700 /home/aiwe
   ```

## As `aiwe`

Switch from root to the user. `exit` brings you back to root.

```sh
su - aiwe
```

1. Install Claude and Codex. Each lands in the home folder of the user.

   ```sh
   curl -fsSL https://claude.ai/install.sh | bash
   curl -fsSL https://chatgpt.com/codex/install.sh | sh
   ```

2. Log in to each, once. The server has no browser, so each gives a link to open on your own computer:

   - `claude`: open the link it shows, sign in, and paste the code from the page into the terminal.
   - `codex login --device-auth`: open the link and enter the code it shows. ChatGPT may first ask you to
     allow this kind of login in its security settings.

   A login lives in the home folder of the user: it stays through an update of aiwe, a restart, and a
   deleted data dir.

3. Install aiwe and start it, as the README says under [Install](../README.md#install).

4. Open the app through [an SSH tunnel](#an-ssh-tunnel) and create the admin. Every user of the server can
   open aiwe at `127.0.0.1`, where only its sign-in stops them: pick strong passwords.

If a command is not found after its install, run `exit` and `su - aiwe` again.

## Autostart

An app started with `aiwe start` is gone after a reboot or a crash. A systemd service starts aiwe with the
server, and again when it crashes.

1. As `aiwe`, stop the app: `aiwe stop`.

2. As root, write `/etc/systemd/system/aiwe.service`:

   ```ini
   [Unit]
   Description=aiwe
   After=network.target

   [Service]
   User=aiwe
   # Where aiwe, claude, codex, uv and git are. The agents get this PATH too.
   Environment=PATH=/home/aiwe/.local/bin:/usr/local/bin:/usr/bin:/bin
   Environment=LANG=C.UTF-8
   ExecStart=/home/aiwe/.local/bin/aiwe serve
   # Only aiwe gets the signal to stop: it ends its agents itself, and stores their messages.
   KillMode=mixed
   Restart=on-failure

   [Install]
   WantedBy=multi-user.target
   ```

3. As root, start the service now and at every boot:

   ```sh
   systemctl daemon-reload
   systemctl enable --now aiwe
   ```

From then on root runs the app, in place of `aiwe start` and `aiwe stop`:

- `systemctl restart aiwe`: after an update of aiwe or a change of `config.toml` other than its tables `voxo`
  and `taskwe`, which work at once.
- `systemctl status aiwe`: whether it runs.
- `journalctl -u aiwe`: its output.

## A version not released yet

To try the code of a checkout on the server before a release, run this in the checkout, on your computer. The
server needs the service from [Autostart](#autostart), and you need SSH access to it as root:

```sh
just deploy-dev root@server
```

It builds the checkout as it is, uncommitted changes too, installs it for the user `aiwe` and restarts the app.

- The restart stops the agents that write.
- The app shows the version in `pyproject.toml`, which may be the same as that of the last release.
- A new migration changes the real database at the start, and an older version then does not work with it. To go
  back, you also need the copy the app made, `aiwe.db.v<N>`: what was written after the update is lost.

To go back to the last release, run this on the server as `aiwe`, and then `systemctl restart aiwe` as root.
`uv tool upgrade aiwe` does not do it: it looks for the version where the last one came from.

```sh
uv tool install --reinstall aiwe@latest
```

## Updates of Claude and Codex

Claude Code updates itself in the background, and the new version runs from its next start.

To update a CLI now, press Update in its row on the Software page of the Admin page. The app runs the
CLI's own update, `claude update` or `codex update`, and then asks its agents for their models again. It
refuses while an agent of that CLI works. Then press Check for each agent. The rules are in
[Agents](agents-work.md#updating-a-cli).

Through Cloudflare a request ends after about 100 seconds with an error page. The update goes on: open
the Software page again later, and it shows the new version.

Update by hand, not on a schedule: a new version may change how aiwe talks to it. When agents start to
fail, suspect a new version of a CLI first, of Claude Code too.

A model that came out with no new version of its CLI shows after Reload models on the Agents page.

## From other devices

aiwe listens only on the server itself, at `127.0.0.1`. There are two ways to reach it from elsewhere:

- [An SSH tunnel](#an-ssh-tunnel): nothing to set up, for one person at a computer.
- [Cloudflare Tunnel and Access](#cloudflare-tunnel-and-access): optional. A public name with HTTPS and a
  second sign-in in front of the app, for any device with a browser.

## An SSH tunnel

On your computer, run:

```sh
ssh -L 7788:127.0.0.1:7788 user@server
```

While it runs, open `http://127.0.0.1:7788` on your computer. aiwe needs no `config.toml` for this.

## Cloudflare Tunnel and Access

A request then takes this path:

```text
browser → https://aiwe.example.com → Cloudflare Access checks the person
        → tunnel → cloudflared on the server → aiwe on 127.0.0.1:7788
```

`cloudflared` is a program on the server that connects out to Cloudflare, so no port of the server is
opened. Access is a sign-in that Cloudflare runs before the tunnel: it lets in only the email addresses
you list, and a person proves an address with a code sent to it. After that aiwe asks for its own
username and password.

Know the cost: Cloudflare decrypts the traffic on its side, and a file sent through it is limited to
100 MB.

Menu names below are those of the Cloudflare dashboard in November 2026.

### Before you start

- The DNS of your domain is managed by Cloudflare.
- aiwe runs on the server.
- Two-step login is on for the Cloudflare account and for the mailbox of every address you will list.
  Whoever controls the Cloudflare account can remove the check, and whoever reads a listed mailbox
  passes it.
- Pick a subdomain that does not tell what runs there. The steps below call it `aiwe.example.com`.

Add no DNS record by hand: the tunnel adds it. Do the steps in this order, so the name is never open
without its check.

### 1. Open Zero Trust

In the dashboard, select **Zero Trust**. The first time, choose any team name and the **Free** plan.

Go to **Access controls** > **Access settings** and note the team domain, a name like
`myteam.cloudflareaccess.com`.

### 2. Add the login method

Go to **Integrations** > **Identity providers** > **Add new identity provider** and choose
**One-time PIN**.

### 3. Create the Access application

Go to **Access controls** > **Applications** and add an application. In the dialog, on the tab
**Self-hosted and private**, choose **Public DNS** and press **Continue with Self-hosted and private**.

- **Destinations** > **Public hostnames**: enter the subdomain and pick the domain. Leave **Path** empty.
- **Access policies**: press **Create new policy**. Give the policy a name and the action **Allow**.
  Under **Include**, pick the selector **Emails** and enter each address as its value. Never use
  **Everyone** or **Emails ending in**. Press **Save policy**.
- **Authentication**: turn off **Accept all available identity providers**, and choose **One-time PIN**
  in the list under it.
- **Details**: give the application a name.

Press **Create**, open the application again, and copy the **Application Audience (AUD) Tag** from the
tab **Additional settings**.

### 4. Create the tunnel

Go to **Networks** > **Tunnels** > **Create Tunnel**. Under **Setup Environment**, choose **Debian** and
the architecture of the server: `uname -m` prints `x86_64` for **64-bit** and `aarch64` for **arm64**.

On the server, as root, run the commands of **Install cloudflared** and then of **Install as service**:
they install `cloudflared` and start it as a service. The second command holds the token of the tunnel:
treat it as a password.

When the page shows the connection under **Connection Status**, press **Continue**. Then open the tunnel
in the list, press **Add route**, and choose **Published application**. In the route, set:

- **Subdomain** and **Domain**: the same as in the Access application. **Full hostname** then shows the
  name the application guards;
- **Service URL**: `http://127.0.0.1:7788`;
- under **Additional application settings** > **Access**, turn on **Protect with Access**. Enter the
  **Team name**, the first part of the team domain, and paste the AUD tag from step 3, then press Enter.

Press **Add route**.

### 5. Tell aiwe

Write `config.toml` in the data dir, `~/aiwe` by default:

```toml
public_host = "aiwe.example.com"

[cloudflare_access]
team_domain = "myteam.cloudflareaccess.com"
audience = "the tag from step 3"
```

Then restart aiwe: it reads these keys only when it starts. With the table `cloudflare_access`, it refuses
every request under the public name that did not pass Access, so a mistake in the setup of Cloudflare does
not open the app.

### 6. Check

- On a phone with Wi-Fi off, open `https://aiwe.example.com`. You enter your email address and the
  code, then sign in to aiwe.
- On any computer, run `curl -i https://aiwe.example.com/login`. The answer is a redirect to the team
  domain, never the sign-in page of aiwe.
- On the server, run `curl -i -H "Host: aiwe.example.com" http://127.0.0.1:7788/login`. The answer is
  `403` with `no valid Cloudflare Access token`: aiwe itself refuses a request that did not pass Access.

### When a request is refused

- `Invalid host header`: `public_host` differs from the name of the route.
- `no valid Cloudflare Access token`: `team_domain` or `audience` is wrong, or the request did not come
  through Access.

## Dictation

Dictation is optional. It needs [voxo](https://github.com/pybass/voxo), which runs under a user of its
own, so that other apps of the server can use the same one.

1. As root, create the user `voxo`, the way `aiwe` was created.
2. As `voxo`, install and start voxo, and print its token with `voxo token`.
3. Set the address and the token of voxo on the voxo page of Admin, as the README says under
   [Dictation](../README.md#dictation).
