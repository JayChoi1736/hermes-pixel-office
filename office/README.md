# Task board office

This folder is a second office page. It shows the cards of your Hermes Kanban boards as papers that your bots carry to
each other. It reads the databases that Hermes already writes, so it needs neither the plugin in the root of this
repository nor a change to your bots.

![Pip carries a finished card to Moss for review](handoff.gif)

You need Python 3.9 or newer and no packages. The phone page also needs the `openssl` command and a Python with scrypt.
The Python that Apple ships has no scrypt. The one from python.org has it.

## Try it with invented data

1. Clone the repository and start an invented working day:

   ```bash
   git clone https://github.com/JayChoi1736/hermes-pixel-office
   cd hermes-pixel-office
   python3 -m office.demo --busy 4
   ```

2. In a second terminal, start the office from the same folder:

   ```bash
   python3 -m office --config office/config.example.json
   ```

3. Open http://127.0.0.1:8113. A card goes to review, comes back once, goes to review again, and is done.

Press Ctrl-C in both terminals to stop. `python3 -m office.demo --crowd` shows about 20 characters and 60 cards.

## Use it with your Hermes

1. Copy the example settings. Git ignores `office/config.json`.

   ```bash
   cp office/config.example.json office/config.json
   ```

2. Edit `office/config.json`. Remove `hermes_home`, so that the office reads `~/.hermes`. Replace the invented
   `profiles`, `lead`, `projects`, and `jira_base_url` with yours.
3. Run `python3 -m office`.

The plugin in the root of this repository also uses port 8113. Set another `port` if you run both.

## What you see

- The wall has four columns: waiting, in development, in review, and done in the last 24 hours. Each card is one paper
  in the colour of its board. A blocked card has a red pin. A long column ends with "+N", which opens the full list.
- Each bot has one area with its name. Each of its running cards has a worker there, with the paper on the desk and a
  speech bubble. All chats of a bot share one seat. A bot without work has one resting character.
- Subagents stand beside the seat of the job that started them.
- A card that goes to review, comes back, or is finished is carried there once. At most three papers are on their way
  at the same time. The other changes appear at once. Loading the page replays nothing.
- When a card has an open question for you, the lead bot stands by the door with the number of questions.
- A bot without work sometimes gets coffee, chats at the water cooler, waters the plant, or takes a nap. New work brings
  it back to its desk at once. An office cat walks around and likes the keyboards of working bots.

![Two bots chat at the water cooler, and the cat lies down on a keyboard](idle.gif)

None of the idle life comes from a record. The "Idle life" switch at the top turns it off, and your browser remembers it.

Select a worker or a paper to open its card. The card shows its full title, an open question, the first line of a newer
reason if there is one, and the last five tool uses of its worker. Select a name to list all jobs of that bot. Select
the lead at the door to read the questions. Tab, Enter, and Esc work too. If your system asks for reduced motion, nobody
walks, no paper flies, and the cat sleeps.

## Open it on a phone

The phone page is off by default. It is a second server with HTTPS and a password, for devices in your own network.

**Do not forward this port to the internet.** The page is made for a home or office network only.

1. In `office/config.json`, set `lan.enabled` to `true`. Put the name or the IPv4 address of this computer in
   `lan.hosts`. The page answers only to these names.
2. Set a password of at least 10 characters. You type it in the terminal, which does not show it:

   ```bash
   python3 -m office set-password
   ```

3. Start the office again with `python3 -m office`. It prints the phone address and the fingerprint of its certificate.
4. Open the address on the phone. The first visit shows a certificate warning, because this computer made the
   certificate itself.
5. Before you accept the certificate, open its details on the phone. Compare the SHA-256 fingerprint with the one in the
   terminal. `python3 -m office fingerprint` prints it again. If they differ, do not continue.
6. Log in. The phone stays logged in for 30 days. A new password logs out every device.

After five wrong passwords a device waits one minute. After 20 wrong passwords in one minute, every new login waits.

If the phone gets no answer, allow incoming connections for your Python in the firewall settings of the computer.

The certificate, its key, the password hash, and the sessions are `lan-*` files next to your settings file. Only your
user can read them, and Git ignores them in this folder.

## Settings

Every setting is optional. `--config FILE` selects another file, and relative folders count from that file.

| Setting | Default | Meaning |
|---|---|---|
| `title` | `Hermes Pixel Office` | Name of the office |
| `language` | `en` | `en` or `ko`. Each language is one file in `lang/`. |
| `port` | `8113` | Port of the local page, which only this computer can open |
| `hermes_home` | `~/.hermes` | Folder with `kanban.db` and `profiles/` |
| `boards_dir` | `kanban/boards` in `hermes_home` | Folder with one folder per board |
| `profiles` | none | Profile to display name. These bots are always in the room. |
| `hidden_profiles` | none | Profiles without a character. Their names still appear on cards. |
| `lead` | none | Profile that stands by the door when a question is open |
| `projects` | none | Board to `name` and `color`, instead of what the board itself says |
| `jira_base_url` | none | Makes the ticket key of a card a link to `<url>/browse/<key>` |
| `ticket_pattern` | `\[([A-Z][A-Z0-9]*-\d+)\]` | Finds the ticket key in a title. It needs one group. |
| `marks` | see `config.example.json` | How a comment starts when it is a question, a decision, a hold, or a reason |
| `lan` | off | `enabled`, `port` (`8114`), and `hosts` of the phone page |

A question is open while its card is in triage or blocked and no later comment starts with a decision mark. A hold hides
the question until the card is blocked again. The office shows the text of a question only above its first `---` line.
When a card is blocked again after a decision, it shows the new reason and nothing that was said before the decision.

## What it reads and what it hides

- The office opens every database read-only. No page can change a card, message a bot, or run a command.
- From a session it uses only the names of the tools, and turns them into words such as "Reading code". Commands, file
  contents, tool arguments, and tool output stay in the database.
- Card text that looks like a key, a token, or a password is masked. The rules know common formats only, so do not put
  secrets on cards.
- The page loads nothing from other sites.
- A missing or locked database leaves that board or bot empty until it can be read again.

## Run the tests

```bash
python3 -m unittest discover -s office/tests -t .
```

To see the same idle life twice, add a seed to the address, for example http://127.0.0.1:8113/?seed=7.
