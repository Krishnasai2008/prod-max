# notes-site

The study-notes website that goes with `pm`: your Markdown notes as a private site behind a login, with
progress ticks, a to-do list, a study clock, a stats page and a Planner box fed by `pm`. It is free to host on
Cloudflare Pages. How it works inside: [ARCHITECTURE.md](ARCHITECTURE.md).

## Put your copy online (once, about 15 minutes)

You need a free GitHub account and a free Cloudflare account.

1. **Make a private copy of this repo.** Don't press "Fork": a fork of a public repo is always public, so anyone could
   read your notes on GitHub, whatever login the site has. Instead, open <https://github.com/new/import>, give
   `https://github.com/Krishnasai2008/prod-max` as the address, name it (`my-notes`, say) and choose **Private**.
   Then get it onto your computer:

   ```sh
   git clone https://github.com/<you>/my-notes ~/my-notes
   ```
2. **Create the site.** Cloudflare dashboard → Workers & Pages → Create → Pages → Connect to Git, and pick your
   repo. Build settings:
   - Build command: `bash build.sh`
   - Build output directory: `site`
   - Root directory: `notes-site`
3. **Add your login.** In the Pages project → Settings → Variables and Secrets, add `SITE_USER` and
   `SITE_PASSWORD` (choose the type "Secret" for the password). For a second person, add `SITE_USER_2` and
   `SITE_PASSWORD_2`. Each login keeps its own progress, stats and planner. Optional: to host a
   `pm versus` scoreboard for friends, add `VERSUS_USER` and `VERSUS_PASSWORD` per friend
   (`VERSUS_USER_2` + `VERSUS_PASSWORD_2` for the next one). That login opens only the scoreboard, nothing
   else on the site. Redeploy after adding variables.
4. **Add storage.** Workers & Pages → KV → Create a namespace (any name). Then in the Pages project →
   Settings → Bindings → Add → KV namespace, with the variable name `BACKUP` and that namespace.
5. **Set the address.** Put your site's address (`https://<project>.pages.dev/`) as `site_url` in
   `mkdocs.yml`, commit and push. Every push to `main` rebuilds the site. Open the address and log in.

## Write notes

Each top-level folder in `docs/` is one subject, and every `.md` file in it is a note. The first `# ` heading
is the note's title. A `.nav.yml` with `title: …` names the folder. Delete `docs/example/` once you have your
own. Leave `docs/javascripts/`, `docs/stylesheets/` and `docs/stats.md` alone: they are the site itself.
`docs/index.md` and each folder's `index.md` are generated at build time.

Commit and push to publish. Never commit a password: the login lives only in Cloudflare's settings.

To get newer versions of the site itself: `git pull https://github.com/Krishnasai2008/prod-max main`, then push.

**Already made a public fork with your notes in it?** Make the private copy as above and add your notes to it, point
the Cloudflare project at the copy (or make a new project), and delete the fork (its Settings → Danger zone). What was
public may have been copied by others. `pm doctor` warns when the notes folder pm knows is in a public repo.

## Connect pm

```sh
pm set notes_url https://<project>.pages.dev
pm set notes_dir ~/my-notes/notes-site/docs     # wherever your clone is
```

Then give `pm` the login. It asks for the user name and password, and checks them against the site:

```sh
pm login
pm stats --push      # prints "pushed N KB to <project>.pages.dev"
```

The daemon (`pm watch --install`) pushes every hour and picks up what you add on the site's home page every
5 minutes. The stats page is at `/stats/`. With pm's `versus_url` set, the home page also shows a
Versus box under the Planner box (see [Versus](../docs/reference.md#versus)).

## Tests

```sh
node --test tests/*.test.mjs
python3 -m unittest discover -s tests
```
