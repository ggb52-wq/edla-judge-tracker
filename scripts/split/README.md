# Splitting the old assets/app.js into page modules

The site's script was one file, `assets/app.js`, until the redesign foundation (Dec. 19, 2026). It is now one ES module
per page in `assets/js/`, with no build step. These tools did the split and can do it again from a newer `app.js`
(for example, one changed on `main` while the redesign was on its branch):

    node scripts/split/mkranges.mjs path/to/app.js /tmp/ranges.json   # section headers -> line ranges
    node scripts/split/split.mjs path/to/app.js /tmp/ranges.json /tmp/out scripts/split/force.json

`split.mjs` parses the file, assigns each top-level statement to a module by its section, moves the names in
`force.json` into `shared.js` (so `shared.js` imports no page module), and writes each module with the imports and
exports its names need. It prints any cross-module write and any name another module reads while it loads; both must be
empty. Before splitting, the two cache resets in `refreshData()` were turned into `resetActCache()` and
`resetCalCache()`, because a module cannot assign another module's variable.
