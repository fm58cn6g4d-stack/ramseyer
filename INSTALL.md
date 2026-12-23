# Installing ramseyer

This guide takes you from nothing to a first report in about 15 minutes. You don't need to know how to program;
you'll type (or paste) four commands. ramseyer runs entirely on your own computer, and your drafts are never
uploaded.

**What you need**

- A Mac (macOS 12 or later) or a Linux computer. On Windows, install WSL first (search for "Install WSL" on
  Microsoft's site), then follow the Linux steps in the Ubuntu window it gives you.
- About 3 GB of free disk space.
- An internet connection for the install and for updates. Analyzing a draft doesn't upload it anywhere.

## 1. Get the ramseyer folder

1. On the ramseyer page on GitHub, click the green **Code** button, then **Download ZIP**.
2. Open your Downloads folder and double-click the ZIP. You get a folder called `ramseyer-main`.
3. Move that folder into your **Documents** folder.

## 2. Open Terminal

- **Mac:** press Command and Space together, type `Terminal`, and press Return.
- **Linux:** open the Terminal app from your applications.

A window with a blinking cursor appears. You type commands there and press Return after each one.

## 3. Run the installer

Copy these two lines into Terminal, pressing Return after each:

```sh
cd ~/Documents/ramseyer-main
bash scripts/install.sh --weekly-update
```

The installer does five things, and it says which step it is on:

1. It installs **uv**, a small tool that installs Python for ramseyer.
2. It installs Python 3.11 and ramseyer inside the ramseyer folder.
3. It creates a settings file. There is nothing you need to fill in.
4. It downloads the U.S. Code from the Office of the Law Revision Counsel and builds ramseyer's copy. This takes
   about 3 minutes.
5. It puts a **ramseyer** icon on your Desktop.

`--weekly-update` also keeps the Code current: every Monday morning, ramseyer checks for a newer release and
downloads it. Leave it off if you'd rather update by hand from the app.

When it finishes, you see `Done.` If something goes wrong, see *If something goes wrong* below.

## 4. Your first report

1. Double-click the **ramseyer** icon on your Desktop.
   - On a Mac, the first time, macOS may say it can't verify the file. Right-click the icon, choose **Open**, then
     choose **Open** again. You only need to do this once.
   - A Terminal window opens. Leave it open while you use ramseyer, and close it when you're done.
2. Your web browser opens the ramseyer page. It runs only on your computer.
3. Drag `examples/sample-draft.xml` from the ramseyer folder onto the page, then click **Analyze**.
4. After a few seconds, the results appear in tabs:
   - **Summary:** the instructions sorted into Clean, Needs review and Broken. Each item that needs review has
     **Accept** and **Reject** choices, which apply at once.
   - **Comparative print** and **Working redline:** the Code as the bill would change it.
   - **Ripple graph:** what else in the Code refers to the sections the bill changes.
   - **Ledger and flags:** authorizations of appropriations, and things to check.
   - **All instructions:** every instruction with its status.
5. Click **Download the Word version** for a .docx of the comparative print.

To see the review choices at work, analyze `examples/sample-with-review.xml`. It has one item that needs review.

Your own drafts work the same way: Word (.docx), plain text (.txt or .md), or bill XML.

## Where things are saved

Each analysis also writes a report folder on your computer, at `ramseyer-main/var/app/<number>/`. The app shows its
location. The folder holds:

| File | What it is |
| --- | --- |
| `summary.html` | The three groups, with counts, the Code release point and a fingerprint of your draft |
| `comparative.html`, `comparative.docx` | The comparative print |
| `ripple.html` | The ripple graph |
| `ledger.csv`, `flags.json` | The authorization ledger and the flags |
| `ir.json` | Every instruction as ramseyer read it, with its status |
| `run.log` | Versions, timings and settings, so the run can be repeated |
| `decisions.json` | Your Accept and Reject choices (once you make one) |

## Keeping the Code current

The page tells you when a newer copy of the U.S. Code is out, and offers an **Update** button. Updating takes
about 3 minutes, and you can keep working in the meantime. If you used `--weekly-update`, this happens on its own.

## If something goes wrong

- **`command not found: uv`** after step 1: close Terminal, open it again, and repeat step 3. The installer
  continues where it stopped.
- **"Only … MB free"**: free up some disk space, then run the installer again.
- **The download in step 4 fails**: check your internet connection, then run the installer again.
- **The page says "Could not check for a newer copy of the Code"**: you're offline. Analysis still works.
- **Anything else:** copy the last lines from the Terminal window and send them to whoever set up ramseyer for
  you.

## Removing ramseyer

Delete the `ramseyer-main` folder and the ramseyer icon. If you used `--weekly-update`, also run `crontab -e` in
Terminal and delete the line that mentions `ramseyer sync`.
