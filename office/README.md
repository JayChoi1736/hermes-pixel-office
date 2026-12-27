# Task board office

This folder is a second office page. It shows the cards of your Hermes Kanban boards as papers that your bots carry to
each other. It reads the databases that Hermes already writes, so it needs neither the plugin in the root of this
repository nor a change to your bots.

![Pip hands a file to Moss for review, and gets it back with a red mark](handoff.gif)

You need Python 3.9 or newer and no packages. The phone page also needs the `openssl` command and a Python with scrypt.
The Python that Apple ships has no scrypt. The one from python.org has it.

## Take the tour

The tour shows every feature in 13 scenes and takes less than three minutes. Everybody and everything in it is made up.

1. Clone the repository and start the tour. You can choose any free port:

   ```bash
   git clone https://github.com/JayChoi1736/hermes-pixel-office
   cd hermes-pixel-office
   python3 -m office.demo --tour --port 8121
   ```

2. Open http://127.0.0.1:8121. The tour begins when the page opens.

![Scenes of the tour: a file goes to review, subagents start, and the bots meet](tour.gif)

The bar at the top says what happens. **Pause** holds the next event, and movements that have begun still end. **Next** goes to the
next scene, and **Again** repeats the present one. The page goes to the meeting room and back by itself. For the last scene
it closes the office for a moment, so that there is a hand-off to replay.

Each scene writes the same kind of records as real bots, and the page draws them as in your own office. A normal office has
neither the bar nor its buttons. `--language ko` shows the tour in Korean. Press Ctrl-C to stop the tour and delete its data.

## Try a whole day

The other demo plays an endless working day in a normal office.

1. Start the day in the folder of the repository:

   ```bash
   python3 -m office.demo --busy 4
   ```

2. In a second terminal, start the office from the same folder:

   ```bash
   python3 -m office --config office/config.example.json
   ```

3. Open http://127.0.0.1:8113. A card goes to review, comes back once, goes to review again, and is done. The strip below
   the wall shows three runs: one with parallel cards, a blocked one, and a finished one.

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
- A bot in a [workshop](#settings) chat wears a helmet and an orange vest, and swings a hammer while it changes something.
- A subagent is a small figure with a yellow badge, in the shirt of its team. It takes a slip of paper from the desk of the job
  that started it to a place in front of that desk, says what it does, and brings the slip back when it ends. Each job shows
  three of them, and "+N" opens the list of all. Whoever goes back has a green slip and no badge, and is not counted any more.
- When a card goes to review, its worker brings the file to the reviewer. Both stand face to face under a short caption, and
  the reviewer sits down with the file. A returned file has a red mark, and the caption says how often the card came back.
  A finished card is carried to the wall. If the worker was not in the room, somebody else of that bot brings the file.
- Each hand-off is played once, and at most three at the same time, or two on a phone. Hand-offs of the same bot follow each
  other. The other changes appear at once.
- Hand-offs that happened while the page was closed or hidden wait behind a button, if you set [`replay`](#past-hand-offs).
- When a card has an open question for you, the lead bot stands by the door with the number of questions.
- With [alerts and quota](#alerts-and-quota) set, a button with "!" in the header counts the open problems, and gauges above
  the door show how much AI quota is left. On a narrow page the gauges are a row below the header.
- When the bots [meet](#meetings), one person of each leaves through the door on the left, and a lit sign hangs there until they
  are back. Select the sign to go to the meeting room.
- A bot without work sometimes gets coffee, chats at the water cooler, waters the plant, or takes a nap. New work brings
  it back to its desk at once. An office cat walks around and likes the keyboards of working bots.

![Two bots chat at the water cooler, and the cat lies down on a keyboard](idle.gif)

None of the idle life comes from a record. The "Idle life" switch at the top turns it off, and your browser remembers it.

Select a worker or a paper to open its card. The card shows its full title, an open question, the first line of a newer
reason if there is one, and the last five tool uses of its worker. Select a name to list all jobs of that bot. Select
the lead at the door to read the questions. Tab, Enter, and Esc work too. If your system asks for reduced motion, nobody
walks, no paper flies, subagents are at their places at once, and the cat sleeps. A hand-off then shows its caption and the new owner of the file for a moment.

## Follow a run of cards

A run is a group of cards that share a tenant, usually a chain in which cards wait for each other. The office shows each
run as a railway line, with one station per card and one train per card in progress.

![A finished card sends its train on to the next station](runs.gif)

1. Choose how the tenant of a run starts, for example `run-`. Set it as `runs.prefix` in `office/config.json`.
2. Create the cards with that tenant, and name the cards that they wait for:

   ```bash
   hermes kanban create "Sew the kite" --assignee maker --tenant run-night-market
   hermes kanban create "Fly the kite" --assignee maker --tenant run-night-market --parent <id of the first card>
   ```

The strip below the wall shows three runs, the oldest open ones first. "+N" opens the list of the others. A finished run
stays for 24 hours. Without a run there is no strip.

- A train has the colour of its board, and the bot that has the card drives it. When the card is done, the train goes on
  to the next card that starts. A card that is open again after it was done has a train from the moment a bot starts it.
- When review returns a card, its train rolls back a little and the number after "↩" goes up.
- A red signal stands at a card that is blocked or has an open question, and its train stands at the station. Select the
  signal to read the reason.
- On its way a train passes behind the stations, so their marks and texts stay visible.
- When the final check is done, its train rides to the flag, also while other cards are open. After the run has ended, a train
  stays at the flag. If another card was done last, the train appears there without a ride. On a line without a final check,
  the last card that is done sends its train to the flag.

Select a line to open its map. Cards that can run in parallel have tracks beside each other, and the tracks join where a
card waits for several. The map leaves out a link that a longer path already implies. Select a station to open its card.
The address of an open map, such as `http://127.0.0.1:8113/#run=kite-shop/night-market`, opens the same map again.

Trains share the limit of three animations with the papers. If more happens at once, a ride to the flag is chosen first.
With reduced motion, trains stand at their stations.

### Add what the board does not know

`runs.folder` is optional. The office reads `<folder>/<name>/state.json`, where `<name>` is the tenant without its prefix.
Every field is optional:

| Field | Meaning |
|---|---|
| `board` | Board of the run. The office ignores the file for a run on another board. |
| `tenant` | Tenant of the run. The office needs it only if all cards of the tenant are deleted. |
| `status` | `stalled` and `stopped` appear on the line. `completed` matters only if the final check is not there. |
| `title` | Name of the run, if `runs.names` has none |
| `adopted` | List of card ids with another tenant that belong to the run |
| `verify_id` | Id of the final check, a card of the tenant or an adopted one. Cards that wait for it are not part of the line. |
| `gate_id` | Id of a card that only holds the run back. It gets no station. |

The cards decide when a run ends, and not the file:

- A run is open while one of its cards is open. It ended when the last of them was done. That is usually the final check.
- A card that was done and is open again opens the run again, also if the final check is still done. A card that is created
  after the final check does the same, unless it waits for the final check. Several such cards that lead to one last card are
  another try, and that last card is its final check.
- If the final check is not a card of the run, or was archived while it was open, the line says that it is not there as
  soon as all other cards are done. This run ends only if `status` is `completed`.

A line disappears 24 hours after its run ended. It also disappears 24 hours after its last card was done if neither a card
nor the final check is open. A card that nobody is going to do keeps the line there until you archive the card.

Archiving a card that is done takes its station off the line, and nothing else. The line stays while it has another card,
adopted cards included. To hide a run that you gave up, archive its cards and empty `adopted`. If you delete all cards of
the tenant, the line stays only if the file names both `board` and `tenant`.

While a file is half written, the office uses its last complete version.

## Read meetings, alerts, and past hand-offs

The server can read three more things. Each is off until you set it, and `/state` then has one more entry. The page draws
all of them.

### Meetings

Set `meetings` in `office/config.json`:

| Setting | Meaning |
|---|---|
| `start` | How the card comment starts that opens a meeting. It also holds `thread_id=<id>` and `participants=<id>,<id>`. |
| `result` | How the later comment starts that ends the meeting. The rest of its first line is the result. |
| `conclusion` | How the line starts in which a bot says its conclusion |
| `conclusions` | At most three conclusions, for a green, a red, and a yellow bubble. Any other conclusion is blue. |
| `channel` | Id of a channel in which every thread is a meeting, also without a card |
| `participants` | The ids that stand in `participants=`, each with its profile. Unknown ids are left out. |

`start` and `result` belong together. You can use `channel` without them.

- The sign shows the number of meetings if there are several. The room lies to the left of the office: a table with the participants,
  and a board with the topic, the project, and the time. In a card meeting the `lead` stands at the board. "Office", Esc, or the
  back button of the browser leads back, and the office goes on in the meantime.
- Whoever has not spoken yet has a thinking bubble. A bubble shows the first sentence and the conclusion of the latest
  statement. Select it to read all that this bot said, with the times.
- A bot at work sends one more person, so no card is left alone. When the meeting is over, its result is on the board for
  10 seconds before everybody comes back. The room stays open until you leave it. After that,
  its address leads to the office.
- A statement is a finished answer that a bot gave in the thread of the meeting. Posts of people and scripts are not shown.
- `meetings` in `/state` has the card, the start, the end, the result, the participants, and one line per statement: its first
  plain sentence, in at most 80 characters, and its conclusion. `/statement?meeting=<id>&id=<id>` returns the full text.
- A card meeting ends with its result, with the next meeting on the same card, or after 6 hours. A meeting without a card
  ends when none of its bots was active for 15 minutes.
- The last meeting that ended stays for 10 minutes.
- The chat of a participant has the id of its meeting in `jobs`.
- Ids of chats, threads, and channels stay on the server. In every text, also in the title of a card, they are masked, like
  keys and tokens. The id of a session can hold one of them, so `jobs` has a short hash instead of each id of a session or subagent. `/bot` takes this
  hash as its `session`.

### Alerts and quota

Set `signals` to a JSON file that another program of yours writes every few minutes:

```json
{
  "updated": 1900000000,
  "alerts": [
    {"id": "backup", "kind": "job", "level": "critical", "title": "Nightly copy", "detail": "Failed twice.", "since": 1899990000}
  ],
  "gauges": [
    {"id": "wren", "name": "Wren", "remaining_percent": 46, "reset_at": 1900200000, "checked_at": 1899999000}
  ]
}
```

| Field | Values |
|---|---|
| `updated`, `checked_at` | Seconds since 1970 |
| `since`, `reset_at` | Seconds since 1970, or `null` if not known |
| `kind` | `job` or `quota` |
| `level` | `warning` or `critical` |
| `remaining_percent` | Number from 0 to 100 |

Every field is needed. `signals` in `/state` has the same content. If the file is missing or any part of it is damaged,
both lists are empty and `updated` is `null`. `old` is `true` in that case and when `updated` is more than 20 minutes ago:
the present state is then unknown, which is not the same as no alerts. Replace the file in one step, for example with a
rename, so that the office never sees half of it.

The button in the header is there while an alert is open. It is grey and says "unknown" while `old` is `true`. A gauge is
green from 20 percent, yellow below 20, and red below 5. A check that is more than 7 hours old is grey and shows its time.
Select the button or a gauge to read the details.

### Past hand-offs

Set `replay` to `true`. `replay` in `/state` then has the hand-offs of the last 24 hours, at most the newest 50. Each has
its time and how often its card had been returned by then.

The button "Missed hand-offs" at the top counts those that happened while the page was closed or hidden. Select it to see
the newest five again, one after the other. A blue caption marks each as a replay and shows its real time. Select the button
again to stop. Bots that work stay at their desks, and a new hand-off goes first. Your browser remembers what you have seen.
Its first visit has nothing to replay, and loading the page never starts a replay.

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
| `runs` | off | `prefix`, `folder`, and `names` (run to display name) of [runs](#follow-a-run-of-cards) |
| `workshop` | off | Profile to a list of chat ids in which you work on the bots themselves |
| `meetings` | off | `start`, `result`, `conclusion`, `conclusions`, `channel`, and `participants` of [meetings](#meetings) |
| `signals` | off | File with [alerts and quota](#alerts-and-quota) |
| `replay` | `false` | Whether `/state` has the [past hand-offs](#past-hand-offs) |
| `lan` | off | `enabled`, `port` (`8114`), and `hosts` of the phone page |

A chat in a channel of `workshop`, or in a thread of that channel, puts its bot in work clothes for as long as the chat
counts as a job. The hammer swings while the bot uses `write_file`, `patch`, `skill_manage`, `cronjob_manage`, or
`discord_admin`, and stops when it calls another tool or answers. When one answer calls several tools, the first one
without a result counts, and of a bundle that goes through `tool_call` the first name, because Hermes does not record
which of them runs. When a bot has several such chats, the newest record of them all decides about the hammer, also
after the chat with that record has ended. Its chats in other places neither start nor stop the hammer. A bot in work
clothes always has a desk: if twelve other workers fill its area, it gets a thirteenth for that time. The page never
gets the chat ids.

![Olive in work clothes swings a hammer](workshop.gif)

A question is open while its card is in triage or blocked and no later comment starts with a decision mark. A hold hides
the question until the card is blocked again. The office shows the text of a question only above its first `---` line.
When a card is blocked again after a decision, it shows the new reason and nothing that was said before the decision.

## What it reads and what it hides

- The office opens every database read-only, and it only reads the state files of runs and the file with alerts. No page can change a card, message
  a bot, or run a command.
- From a session it uses only the names of the tools, and turns them into words such as "Reading code". Commands, file
  contents, tool arguments, and tool output stay in the database. If you set `meetings`, it also uses the answers that the
  bots gave there.
- Text of cards, meetings, and alerts that looks like a key, a token, or a password is masked. The rules know common formats only, so do not put
  secrets on cards.
- The page loads nothing from other sites.
- The office reads a database again when its file has changed, and now and then to be sure. In between it keeps the rows it
  needs in memory.
- A database that is missing, or locked when the office has to read it, leaves that board or bot empty until it can be read again.

## Run the tests

```bash
python3 -m unittest discover -s office/tests -t .
```

Some of the tests need Node and are skipped without it. They play invented records to the scripts of the page, without a browser.
One of them tries the check of the tour below in Chrome, and is skipped without it.

One more check watches the whole [tour](#take-the-tour) in a real browser. It needs Node 20 or newer and Google Chrome or
Chromium, and no packages. Give it the size of the window:

```bash
node office/tests/tour_check.mjs 1440x900
node office/tests/tour_check.mjs 390x844 --language ko
```

The check starts a tour of its own on a free port. It fails if a scene does not appear, if a text or a person is covered,
cut off, or outside the window, if the page logs an error, or if the tour does not come to its end. It exits with 0 or 1 and
deletes its data and the profile of its browser. `--reduced` asks the page for reduced motion, and `--pictures DIR` saves a picture of each step. Set `CHROME` if
the browser is not in its usual place, and `PYTHON` to use another Python than `python3`.

To see the same idle life twice, add a seed to the address, for example http://127.0.0.1:8113/?seed=7.
