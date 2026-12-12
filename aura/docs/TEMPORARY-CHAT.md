# Temporary chat

NOVA is a **voice assistant**, not a chatbot. The running conversation is
scratch space: something to hold context for the next sentence, not an archive.

So temporary chats are **on by default**, and the database-backed multi-chat
workflow still exists underneath, one switch away.

## What "temporary" means

| | Temporary (default) | Saved |
| --- | --- | --- |
| Transcript in RAM | yes | yes |
| Transcript in the database | **no** | yes |
| Appears in the chat picker | **no** | yes |
| Survives a reload | **no** | yes |
| Long-term facts captured | yes (see below) | yes |

Turning it on starts a **fresh RAM-only session**. The chat you were already in
is durable by that point, so it simply stays in the picker, exactly where you
left it.

Turning it off starts a fresh *saved* session. It does **not** retroactively
write the temporary transcript — quietly persisting a conversation the user was
told was throwaway is worse than losing it.

## Where the switch lives

- **Conversation panel** — a banner under the header, with a `SAVE CHATS`
  button on it. The chat picker and delete button hide while it is on, because
  offering them would imply a chat is being kept that is not.
- **Settings → Memory → Chat storage** — two switches: *Temporary chats* and
  *Remember important things*.
- `config.temporaryChat` — the value itself, persisted so the choice survives a
  reload. Applied at boot *after* `load()`, so existing chats are still loaded.

## Memory is not the transcript

This is the part worth being precise about, because it is the reason the feature
is safe to leave on.

```
conversation (temporary)  ──►  RAM only, discarded
        │
        └── shouldRemember(input)?
                 │ yes
                 ▼
        preferences ("note.<ts>")  ──►  database, durable
```

Say *"my name is Arjun"* in a temporary chat: **the fact is saved, the
transcript is not.** Nothing else is captured — `shouldRemember()` matches a
short list of durable phrasings (`my name is`, `i prefer`, `i live in`,
`remember that`, `my favourite`), and small talk is ignored.

`shouldRemember()` was defined in `memory-manager.js` from the start but **no
caller ever invoked it**, so the behaviour it implies did not exist. It is now
called from `engine.js` on every user turn, gated on `config.memoryAutoCapture`
(on by default).

## Settings layout

The section picker is a **vertical rail on the right** (`.stab-bar`), inside a
two-column `.settings-main` grid. The nav is declared first in the DOM so the
tab order still reaches it early, then placed in column 2 visually — no JS.
Below 560px it folds back to a horizontal strip above the body.

The modal is widened to `min(96vw, 860px)` for settings only; the shared
`.modal-box` stays 620px so other dialogs are unaffected.

## Tests

- `tests/test-temporary-chat.mjs` — storage. A spy provider records every write,
  so "did it persist?" is answered directly rather than inferred.
- `tests/test-temp-chat-ui.mjs` — markup contracts, CSS placement, and the
  `main.js` wiring, driven through a DOM stub (no browser in CI).

Both are in `tests/run-all.sh`.

### The leak these tests caught

`_touchIndex()` mutated the in-RAM chat index even in temporary mode.
`_saveIndex()` correctly refused to write — but the stale entry then sat in
memory, and **the next legitimate save flushed it to storage**. A throwaway chat
would have reappeared later with no obvious cause. `_touchIndex()` now returns
early in temporary mode, so the index is never touched at all.
