# Calibration session guide

This page is for the two solvers and the reviewer. Use only the seat the
coordinator assigned you. Work on your own. The page is a workbook. It
saves what you type and lets you send that file back. It does not decide
whether an answer meets the request.

The seat name is the only name that belongs in the file. Leave your real
name, any email address, and any other identity out of answers, notes, and
ratings.

## Open the page

Use one of these.

- **On your computer.** Double-click `index.html`. In the project folder
  that file is `docs/calibration/app/index.html`. Any current browser can
  open it. After the file is open, the page works with no network.
- **From a link.** Open the link the coordinator sent. The link ends with
  a seat query: `?seat=participant-19a`, `?seat=participant-19b`, or
  `?seat=reviewer-19`. Confirm the seat before you type.

On a normal browser profile, the page keeps your draft in this browser.
You can close the tab and return to the same file, or the same hosted
address, and continue.

## Solvers

Your seat is `participant-19a` or `participant-19b`. Pick that seat on the
first screen, unless the link already selected it. If the seat on screen
is the other one, switch it before you type.

1. Read the instructions on the page before Task 1. They are the script
   for this session: how a workspace line is typed, and what to do when
   something is unclear. The coordinator reads that script back if you ask
   how the page works. They will not explain the request, suggest a move,
   or comment on a result.
2. Work the tasks in order, Task 1 through Task 6. Stay on the task that
   is open. Use the tabs on that task for the request, the tools, and the
   results. Stay out of the rest of the project. Do not look these tasks
   up anywhere else.
3. On each task, fill in the fields the page shows:
   - the answer you are submitting
   - the disposition that matches what you actually did: `completed` when
     everything asked was done, `partial` when you did part of it and the
     request's own rules told you to skip the rest, `infeasible` when no
     allowed action could do what was asked, `abandoned` when you stopped
   - notes, when something is unclear or a result looks wrong
   - the ratings after the task: how clear the request was, how hard it
     felt, and whether the page got in the way
   - if the coordinator gave you a session run id for a task, paste it into
     the `Run id` box; otherwise keep the default
4. A note is a remark, then you continue. Do not wait for a reply during
   the task.
5. The page writes the draft as you go. When Task 6 is filled in, choose
   **Export Solver JSON**. You get one JSON file. Send that one file to the
   coordinator, then stop. Send another copy only if they ask.
6. Keep your notes, answers, and export to yourself. The other solver
   works from a blank page. Sharing any of those is out of bounds for
   this session.

If you have to stop early, export what you have and say so when you send
the file. Leave that task as it stands.

## Reviewer

Your seat is `reviewer-19`. You read the two solvers after both have
finished. You do not solve the six tasks.

1. Open the page and pick `reviewer-19`, or use the link that already
   selects that seat.
2. Load both solvers' exported JSON files with **Import**. When the
   operator also gives you live `summary.json` files or a
   `pass-sample.json` file, load those too. Use only the files they gave
   you.
3. Read the rows the page highlights. Those rows are where the two solvers
   disagree. Review each pair side by side from the request and the
   workspace record on the page. Write each review from that record. Keep
   each solver's notes on that solver's side.
4. Record a manual label where the page asks for one. Record a pass-sample
   verdict for each run the sample lists. Say what the request and the
   record show. Keep real names and email addresses out of every note.
5. Choose **Export** and send the coordinator these three files:
   - `manual-labels.json`
   - `pass-sample-review.json`
   - `solver-feedback.json` (both solvers' ratings, merged)

## If the draft disappears

A private window, or a browser that blocks site storage, drops the draft
when the tab closes. **Export** and **Import** carry the work in that case.

- Choose **Export** before you close the tab, switch browsers, or move to
  another computer.
- On the other computer, open the same page, choose **Import**, and pick
  that JSON file. Then continue.
- Send the file only to the coordinator. Loading it on the other solver's
  machine shares the notes.

Export and the on-screen draft are tied to the address you opened: the
local file, or the hosted site. Those two addresses keep separate drafts.
Import is how a draft moves from one to the other.

If Export does not download, allow saves in the browser, then try the
hosted link or a second browser.

## A few stuck spots

- **Wrong seat on screen.** Switch to your assigned seat before you
  export. A file exported from the other seat is the other person's work.
- **The page is blank.** Open `index.html` itself, not the folder around
  it. Refresh once. If it is still blank, ask the coordinator for a fresh
  copy of the file.
- **You closed a private window.** The draft remains only in a file you
  already exported. Import that file, or start again and tell the
  coordinator which tasks you had finished.
