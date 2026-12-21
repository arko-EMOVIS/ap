# AP helper mockup

Six screens on made-up data (December 21, 2026, `docs/STATUS.md` Decisions
55). A picture to react to, not the app's code.

To open it, copy `orion.css`, `orion.js`, `icons.js`, `icons-solar.js`,
`m3color.js` and `inter-variable.woff2` from the Orion 2.2.1 skill's
`assets/` beside `index.html`, and write the brand file:
`node <skill>/scripts/brand.mjs --seed '#ce0057' --variant fidelity --out brand.css`.
`node <skill>/scripts/inline.mjs index.html ap-mockup.html` makes one file.
