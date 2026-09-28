# 559Theme vs. UW–Madison Standard HTML Template

A Comparison made by Claude on 9/28/2026 between the current 559Theme and the UW official branding style sheet at  https://brand.wisc.edu/resource/html-templates/

## Context

Mike asked how 559Theme (the Hugo theme behind this and several other sites) compares with
the university's official branded HTML template (brand.wisc.edu/uwmadison_templates, uw-style
v5.3.0), and which changes would bring it closer to university standards without breaking the
sites that use it now (765-26, 559, VisSnacks, uwgraphics, gleicher.github.io).

Sources: the live template HTML and `css/uw-style.css`, plus the brand site's "minimum web
requirements" page. On the theme side: `layouts/baseof.html`, `_partials/{head,header,logo,footer}.html`,
`assets/css/main.scss`, and `presets/_uw-serif.scss`.

## Differences

### Minimum requirements (brand.wisc.edu/applying-the-brand/web)

| Requirement | UW template | 559Theme |
| --- | --- | --- |
| The words "University of Wisconsin–Madison" linked to wisc.edu in the top banner | Red `uw-global-bar` above the header | **Missing** |
| UW logo linked to wisc.edu in the footer | Footer crest | **Missing.** The crest is only in the header, and it links to the site's home page |
| Feedback/contact email in the footer | "Feedback, questions or accessibility issues: …" | **Missing** |
| Privacy notice link, plus "© Board of Regents of the University of Wisconsin System" | Present | **Missing.** The footer shows "© 2026 Michael Gleicher" |
| Digital accessibility policy | Skip link, `<main id="main">`, alt text, ARIA menus, underlined body links | Partial (see below) |

### Accessibility gaps

- The header crest `<img>` has **no `alt`** attribute.
- There is no skip-to-content link. `<main>` appears only in `single.html` and has no `id`.
- Links are set to `text-decoration: none` everywhere. Red links (#c5050c) sit in gray text
  (#4a4a4a), so color alone marks them, and those two colors don't have 3:1 contrast with each
  other. That fails WCAG 1.4.1. The UW template underlines links inside body `p`, `li`, `dd` and
  `dt`. The 765-26 calendar CSS already works around this problem.

### Look and feel (recommended by the brand, not required)

| | UW template | 559Theme `uw-serif` |
| --- | --- | --- |
| Fonts | Red Hat Display for headings, Red Hat Text for body, served from `cdn.wisc.cloud` | Poppins small-caps headings, Georgia body (Google Fonts) |
| Body text | #121212 at 1.125rem, line-height 1.5 | #4a4a4a at 1.1rem, line-height 1.48 |
| Headings | Bold, dark, normal case | UW red, small-caps |
| Links | #036796 (blue) | #c5050c (red); sidebar links are #006cae |
| Palette | `--uwRed #c5050c`, `--uwRedDark #9B0000`, grays #282728 / #e1e5e7 / #f3f3f3 | Same UW red, other grays |
| Width | 75rem (1200px) container, 50rem narrow text column | 1500px container |
| Menu | White nav under the header, with dropdowns and a mobile "Menu" button | Solid red bar |
| Class names | `uw-*` namespace, CSS custom properties | Mainroad BEM (`logo__title`, `menu__item`) with SASS tokens |

What already matches: the crest SVG is the official shield (#c5050c / #282728), UW red is exact,
and the layout is also crest, then title and tagline, then nav.

## Recommended changes (backward compatible)

Mike chose to do all six steps below, with the UW chrome opt-in for each site (off by default).

The principle: everything is additive and controlled by parameters, and the existing presets
and class names stay as they are. Sites that don't set the new parameters build the same HTML,
except for the pure accessibility fixes in step 1.

1. **Accessibility fixes, always on (no visible change):**
   - `logo.html`: add `alt="{{ .Site.Title }} home"` to the crest `<img>`.
   - `baseof.html`: add a visually hidden skip link (`<a class="skip-link" href="#main">`) and
     put `id="main"` on the `.primary` wrapper, so it works for every layout, not just
     `single.html`.
2. **UW-required chrome, controlled by a new `[params.uw]` block:**
   - `globalBar = true`: a new partial `_partials/uw-global-bar.html` that renders the red bar
     with "University of Wisconsin–Madison" linked to <https://www.wisc.edu>, placed above
     `.header-wrapper` in `baseof.html`.
   - `footer = true`: a new partial `_partials/uw-footer.html` that `footer.html` includes. It
     adds the footer crest linked to wisc.edu, a feedback line (`params.uw.feedbackEmail`), the
     privacy notice link (<https://www.wisc.edu/privacy-notice/>), an accessibility link
     (<https://accessible.wisc.edu/>), and "© Board of Regents of the University of Wisconsin
     System". The existing course copyright line and last-modified date stay.
   - Styles go in a new `assets/css/_uw.scss` imported from `main.scss`. It uses UW tokens
     (`$uw-red`, `$uw-red-dark: #9B0000`, `$uw-gray-dark: #282728`) and only styles the new
     classes.
3. **Body link underlines as a token:** add `$content-link-decoration` to both presets and
   apply it to `.content p a, .content li a`. Default it to `underline` in `uw-serif` (this is
   the one visible change, and it's an accessibility fix) and `none` in `mainroad-sans`. Any
   site can override it.
4. **Optional `uw-brand` preset:** a third preset file, `presets/_uw-brand.scss`, with the same
   tokens set to UW values: Red Hat fonts loaded from `cdn.wisc.cloud/fonts/uw-rh/0.0.1/fonts.css`
   (conditional in `head.html`, like Poppins today), #121212 text, #036796 links, bold
   normal-case headings, and a 75rem container. Also add `"uw-brand"` to `$known` in
   `main.scss`. Sites opt in with `params.style.preset = "uw-brand"`; nothing else changes.
5. **Docs:** add the `[params.uw]` parameters and the new preset to `readme.md`, and add a
   `docs/upgrading.md` changelog entry noting the alt text, skip link and underline default.
6. **This site:** turn it on in `hugo.toml` (`[params.uw] globalBar = true, footer = true,
   feedbackEmail = "gleicher@cs.wisc.edu"`). This is a separate commit in 765-26 after the theme
   bump.

Deliberately not included: adopting `uw-style.css` or its `uw-*` markup wholesale (that would
break every shortcode and site override), the template's menu JS and dropdowns, and its
Partners/Quick Links footer columns (demo content, not required).

## Verification

- Before editing, build 765-26 and one other site (VisSnacks) with `tools/baseline.sh`. After
  editing, run `tools/compare.sh` and confirm the HTML diff contains only the alt, skip-link and
  `id="main"` lines when `[params.uw]` is unset, and that the CSS diff contains only the new
  classes and the underline rule.
- Build with `[params.uw]` on. Use Playwright to screenshot the 765-26 home page and a content
  page at 1440px and 390px. Check that the global bar and footer render, and that Tab from page
  load reaches the skip link first.
- Build with `preset = "uw-brand"` and screenshot it to confirm the Red Hat fonts load.
- Run the link-check skill against the built site.
