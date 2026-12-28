Pickers. When the prompt asks for a picker, or you produce candidates for Matt to choose
between (art variants, layouts, anything visual), write a picker manifest and add the
`pick:` line to the report header; the next prompt carries his choices. The manifest is a
JSON file in this repo at a path that survives the merge (committed, or in a shared
folder), its images kept the same way:
    {"name": "art_alts_009",
     "title": "Hero art alternatives",
     "intro": "optional text above the rows",
     "rows": [{"id": "hero", "label": "Hero, idle pose", "note": "optional",
               "options": [{"key": "current", "image": "hero/current.png"},
                           {"key": "1", "image": "hero/alt1.png", "label": "warmer"}]}]}
`name` is a slug (lowercase letters, digits, `_` or `-`), unique in the project. The first
option in a row is the current one, and picking it means keep it: no row starts chosen, and one
Matt leaves comes back *not answered*. `key` is what the next prompt uses, unique within its
row, as row ids are within the file. `image` is relative to the manifest, inside the repo,
and PNG, JPEG, GIF, WebP, AVIF or SVG; `intro` and `note` are optional. Give an option a
plain one-line `label` saying what it is ("pencil sketch, warm light") unless its image and
key make that obvious; cut near-duplicates first, and keep a row to one kind of choice (new
paintings, or ways to lay one out, never both). For keep or
drop per option, give the row `"kind": "many"`: the choice comes back as the kept keys.
When the prompt speaks of several picks from such a row, add `"expect": N` to it, the number
hoped for: saving fewer asks Matt first.
Rows start with nothing selected (leave out `default`): Matt selects the few he likes. Each
image shows a few pieces where they can be judged (close-ups, a couple of cards), never a
whole-UI sheet; split into more rows or options rather than shrink content to fit. Generated
images go in a shared folder when the repo has one; commit build output only if the prompt
says to. When the result is a script run on his choices (a blind test's key, a tally), add
`"on_pick": "<command>"`: run read-only in the main checkout after each save (`{choices}` is
the choices file; 2 min cap), its output shown to the planner with the picks, no item needed.
Never delete a picker's manifest or images, an earlier round's included: conductor
retires them once a later round, `<name>_r<N>`, is saved, keeping every picked image in place.
