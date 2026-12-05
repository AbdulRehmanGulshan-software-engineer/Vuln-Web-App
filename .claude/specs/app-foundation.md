# Software Specification Document (Implementation Addendum)

**Feature:** App Foundation
**Companion documents:** `docs/PRD.md`, `docs/TDD.md`
**Status:** Draft for implementation

---

## 1. Scope

This document captures **only the implementation-level behavior** needed to reproduce the application exactly: runtime behavior, user flows, response formats, visual design values, validation, session handling, and test criteria.

It deliberately **omits** content already in `docs/PRD.md` and `docs/TDD.md`:

- product goals, audience, and success metrics
- system architecture and component layering
- technology stack and dependency versions
- vulnerability descriptions, root causes, and exploitation steps
- database schema definitions
- endpoint inventories (method/path tables)

Where this document and the companion documents disagree, this document is authoritative for implementation. The disagreements are listed in §17.

Conventions: "MUST" is mandatory for a compatible rebuild. HTTP redirects issued by the server use status **303 See Other** unless stated otherwise.

---

## 2. Runtime Behavior

| # | Behavior | Implementation requirement |
|---|----------|----------------------------|
| RB-01 | **Automatic database initialization** | On application startup, `init_db()` runs before the first request is served. It executes the table creation statement with `IF NOT EXISTS`, so it is safe to run on every boot. |
| RB-02 | **Missing DB file recreated automatically** | If the database file does not exist at startup, SQLite creates it during `init_db()`. If the file is deleted while the app runs, the next call to `get_db()` MUST recreate it **with the table**. `get_db()` therefore re-runs the idempotent table creation on every connection it opens. |
| RB-03 | **Data preserved across restarts** | The database is a file on disk, not in memory. Startup never drops, truncates, or reseeds data. Users registered before a restart can log in after it. |
| RB-04 | **Static assets available after boot** | `frontend/static/` is mounted at `/static` before the server accepts requests. `/static/css/styles.css` and `/static/images/*` resolve immediately after startup. |
| RB-05 | **Templates loaded from disk per request** | HTML pages (`login.html`, `signup.html`, `dashboard.html`) are read from `frontend/templates/` with a plain file read (UTF-8) **on every request**. No template engine, no in-memory cache, no startup preload. Editing a template file shows up on the next page load without a restart. |
| RB-06 | **Dashboard runtime string substitution** | Before `dashboard.html` is returned, the server replaces **every** occurrence of the literal token `{{username}}` with the session's `username` value using plain string replacement (`str.replace`). No escaping or other transformation is applied. No other tokens exist. |
| RB-07 | **Authentication state = session presence** | A request is authenticated if and only if the signed session cookie decodes to a session containing the key `user_id`. The database is **not** queried to re-validate the user on protected requests. |
| RB-08 | **Connection lifetime** | Each operation opens a connection through `get_db()`, commits if it wrote anything, and closes the connection before the response is returned. |

---

## 3. User Flows

### 3.1 Registration

1. **Form.** The user requests `GET /signup`. The server reads `signup.html` from disk and returns it (200, `text/html`).
2. **Client validation.** On submit, JavaScript compares `password` with `confirm_password`.
   - If they differ, `event.preventDefault()` stops the submit. The red message `Passwords do not match` appears in the element directly under the confirm field. The page does not reload.
   - If they match, the message is cleared and the browser submits normally.
3. **Submit.** The browser sends a standard form POST (`application/x-www-form-urlencoded`) to `/signup` with fields `username`, `email`, `password`, and `confirm_password`. The server ignores `confirm_password`.
4. **Create.** The server checks that `username`, `email`, and `password` are non-empty, hashes the password, and inserts the row.
5. **Redirect to login.** On success the server responds `303 → /login`. The browser follows it and shows the login page.
   - On failure the server returns an HTML error response (§6.1). It does not redirect.

### 3.2 Login

1. **Form.** The user requests `GET /login`. The server returns `login.html` (200).
2. **Client-side fetch.** On submit, JavaScript calls `event.preventDefault()` and sends `fetch('/login', { method: 'POST', body: new FormData(form) })`. This produces a multipart form POST with `username` and `password`.
3. **Process response.** JavaScript parses the JSON body.
   - `success === true`: go to step 5.
   - `success === false`: put `message` into the error area, make the area visible, and stay on the page with no reload. The password field is cleared. The username field keeps its value.
   - Network or JSON parse failure: show `Something went wrong. Please try again.` in the error area.
4. **Session.** Before responding with success, the server writes `user_id`, `username`, and `email` into the session (values come from the matched **database row**, not from the submitted input). The `Set-Cookie` header carries the signed session.
5. **Redirect to dashboard.** The client runs `window.location.href = data.redirect`, where `data.redirect` is `/welcome`.

### 3.3 Dashboard

1. **Request.** The browser sends `GET /welcome` with the session cookie.
2. **Check auth.** If `user_id` is missing from the session, respond `303 → /login` and stop.
3. **Load template.** Read `dashboard.html` from disk (RB-05).
4. **Inject username.** Replace every `{{username}}` with `session["username"]` (RB-06).
5. **Respond.** Return the resulting HTML, status 200, `text/html`.

### 3.4 Logout

1. **Initiate.** The user clicks the dashboard **Logout** button. It is an `<a href="/logout">` link, so the request is `GET /logout`.
2. **Clear session.** The server calls `request.session.clear()`. The response replaces the session cookie with an empty session.
3. **Redirect.** Respond `303 → /login`.
4. **Protected resources inaccessible.** Any later `GET /welcome` without logging in again follows §3.3 step 2 and is redirected to `/login`.

---

## 4. Functional Requirements

**FR-01 — Session Management**
Sessions use signed-cookie middleware with cookie name `session`, path `/`, and the middleware's default lifetime (14 days). No server-side session store exists. The session is written only on successful login and cleared only on logout.

**FR-02 — Dynamic User Context**
The dashboard shows the current user's username, taken from the session at request time through `{{username}}` substitution. The template contains the token in at least two places: the hero banner ("Logged in as") and the mission card greeting. All occurrences are replaced.

**FR-03 — Route Protection**
`/welcome` is the only protected route. The check is `"user_id" in request.session`. If it fails, the response is `303 → /login` with no body content requirement. Every other route is reachable without a session.

**FR-04 — Error Handling**
- Registration errors return **HTML** (status 400 for validation/duplicate, 500 for other database errors).
- Login errors return **JSON** `{"success": false, "message": ...}` (status 400 for empty input, 401 for bad credentials, 500 for database errors).
- A missing template file returns status 500, `text/html`, body `<h1>500</h1><p>Template not found: {name}</p>`.
- Unhandled exceptions fall through to the framework's default 500 response.
- Database error messages include the underlying `sqlite3` error text. This is the information leakage documented in TDD §5.1.

**FR-05 — Search Processing**
`GET /search?q=<term>`:
- Matches rows where `username LIKE %term%` **OR** `email LIKE %term%`. Matching is case-insensitive for ASCII, which is SQLite's `LIKE` default. Results are in `id` ascending order.
- Returns status 200, `text/html`, with this body structure:
  ```html
  <h2>Search results for: {q}</h2>
  <ul>
    <li>{username} ({email})</li>
    ...
  </ul>
  ```
- With zero matches, the `<ul>` is replaced by `<p>No users found</p>`.
- A missing or empty (after trimming whitespace) `q` returns status 400 with `<p>Search query is required</p>`.
- The page is an unstyled HTML fragment. It does not use the shared header.

**FR-06 — Persistence**
All user data lives in the single SQLite file defined in TDD §6.4. Every write is committed before its response is sent. RB-01 to RB-03 govern creation and recreation.

---

## 5. Complete Visual Design Specification

All pages link one stylesheet: `/static/css/styles.css`. No external fonts, icon sets, or CSS frameworks are used.

### 5.1 Global Design System

#### 5.1.1 Base

```css
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  font-size: 0.9rem; font-weight: 400; line-height: 1.6;
  color: #1e293b; background: #ffffff;
  padding-top: 70px;               /* clears the fixed header */
}
```

#### 5.1.2 Typography Scale

| Role | Size | Weight | Color | Used for |
|------|------|--------|-------|----------|
| Main titles | 2rem | 800 | `#ffffff` on gradients | Auth left-panel heading, dashboard hero title |
| Section titles | 1.4rem | 700 | `#1a237e` | Mission card title |
| Form titles | 1.7rem | 700 | `#0f172a` | "Sign In" / "Create Account" |
| Card titles | 0.95rem | 700 | `#1e293b` | Vulnerability card titles, process step titles |
| Body | 0.9rem | 400 | `#1e293b` / `#475569` | Paragraphs, descriptions |
| Labels | 0.82rem | 600 | `#475569` | Form field labels |
| Buttons | 1rem | 600 | `#ffffff` | Primary buttons |

Additional: the "Vulnerabilities to Discover" header is 0.8rem, 700, uppercase, `letter-spacing: 0.08em`, color `#64748b`.

#### 5.1.3 Primary Colors

| Token | Hex | Usage |
|-------|-----|-------|
| `--primary` | `#1a237e` | Header title, primary buttons, links, process step cards, gradient stop |
| `--primary-light` | `#3949ab` | Input focus border, hero gradient end, button hover |
| `--primary-dark` | `#283593` | Auth gradient end, button active state |
| `--ink` | `#0f172a` | Form titles (darkest text) |
| `--page-bg` | `#eef1f8` | Dashboard body background |
| `--surface` | `#ffffff` | Header, cards, auth form panel |

#### 5.1.4 Text Colors

| Token | Hex | Usage |
|-------|-----|-------|
| `--text` | `#1e293b` | Default body text, card titles |
| `--text-secondary` | `#475569` | Labels, card descriptions, subtitles |
| `--text-muted` | `#64748b` | Form subtitle, section micro-headers, helper text |
| `--text-on-dark-muted` | `#c5cae9` | Secondary text on blue gradients; also input border color |
| `--text-accent` | `#1a237e` | Links ("Sign up", "Log in") |

#### 5.1.5 Border Radius

| Element | Radius |
|---------|--------|
| Inputs | 8px |
| Buttons | 8px |
| Cards | 12px (mission card), 10px (vulnerability cards, process steps) |
| Status tags (pills) | 6px |
| Numbered badges, decorative circles | 50% |

#### 5.1.6 Shadows

| Name | Value | Applied to |
|------|-------|------------|
| Header | `0 2px 10px rgba(26,35,126,0.08)` | `.app-header` |
| Card hover | `0 4px 16px rgba(26,35,126,0.10)` | `.vuln-card:hover`, `.mission-card` |
| Focus glow | `0 0 0 3px rgba(57,73,171,0.12)` | `input:focus` |

Transitions: `box-shadow 0.2s ease, border-color 0.2s ease, background 0.2s ease, transform 0.2s ease` on inputs, buttons, and cards.

### 5.2 Shared Header (all three pages)

```html
<header class="app-header">
  <div class="app-title">Vulnerable Web App <span>Security Lab</span></div>
  <div class="header-logos">
    <img src="/static/images/PUCIT_Logo.png" alt="PUCIT">
    <img src="/static/images/logixzone-logo.png" alt="LogixZone">
    <img src="/static/images/<third-logo>.png" alt="...">   <!-- see §17, GAP-02 -->
  </div>
</header>
```

| Property | Value |
|----------|-------|
| Position | `position: fixed; top: 0; left: 0; right: 0; z-index: 100;` |
| Height | `70px` |
| Background | `#ffffff` |
| Bottom border | `1px solid #e2e8f0` |
| Shadow | Header shadow (§5.1.6) |
| Layout | `display: flex; align-items: center; justify-content: space-between; padding: 0 2rem;` |
| App title | left side, 1.2rem, 800, `#1a237e`. The inner `<span>` is 400 weight, `#64748b`, with a 0.4rem left margin |
| Logos | right side, `display: flex; gap: 0.75rem;` each `<img>` is `width: 54px; height: 54px; object-fit: contain;` |

### 5.3 Login Page (`login.html`)

#### 5.3.1 Layout

```css
.auth-container {
  display: grid; grid-template-columns: 1fr 1fr;   /* 50/50 split */
  min-height: calc(100vh - 70px);
}
```

#### 5.3.2 Left Panel (`.auth-left`)

| Property | Value |
|----------|-------|
| Background | `linear-gradient(135deg, #0d1b5e 0%, #1a237e 50%, #283593 100%)` |
| Text color | `#ffffff` |
| Layout | flex column, vertically centered, `padding: 3rem 4rem;` |
| Positioning | `position: relative; overflow: hidden;` (contains the circles) |

Content, top to bottom:

1. **Badge label:** `SECURITY LAB`. Inline-block pill, `background: rgba(255,255,255,0.12)`, `border: 1px solid rgba(255,255,255,0.25)`, radius 6px, padding `0.3rem 0.8rem`, 0.72rem, 700, uppercase, `letter-spacing: 0.1em`, margin-bottom 1.25rem.
2. **Welcome heading:** `Welcome Back`. Main title style (2rem / 800), margin-bottom 0.75rem.
3. **Description:** `Sign in to continue your hands-on journey through real-world web vulnerabilities.` Color `#c5cae9`, max-width 420px, margin-bottom 1.5rem.
4. **Bullet list:** `list-style: none`. Each `li` is prefixed by `✓ ` through `::before` (color `#ffffff`, weight 700). Color `#c5cae9`, 0.6rem gap. Items:
   - `Exploit 8 intentional vulnerabilities`
   - `Analyze root causes in real code`
   - `Learn how to fix each flaw`
5. **Decorative circles:** two absolutely positioned `<div class="circle">` elements, `border-radius: 50%; background: rgba(255,255,255,0.07); pointer-events: none;`
   - `.circle-1`: 320×320px, `top: -80px; right: -100px;`
   - `.circle-2`: 220×220px, `bottom: -60px; left: -60px;`
   Text content sits above the circles (`position: relative; z-index: 1`).

#### 5.3.3 Right Panel (`.auth-right`)

| Property | Value |
|----------|-------|
| Background | `#ffffff` |
| Layout | flex, centered both axes, `padding: 3rem 2rem;` |
| Form wrapper | `.auth-form { width: 100%; max-width: 400px; }` |

Form content, top to bottom:

1. **Title:** `Sign In` (form title style), margin-bottom 0.35rem.
2. **Subtitle:** `Enter your credentials to access the lab`, color `#64748b`, margin-bottom 1.75rem.
3. **Username field:** label `Username`, input `type="text" name="username" id="username" required autocomplete="username"`.
4. **Password field:** label `Password`, input `type="password" name="password" id="password" required autocomplete="current-password"`.
5. **Error message area:** `<div id="error-message" class="error-message" role="alert"></div>`, hidden (`display: none`) until populated.
6. **Login button:** `<button type="submit" class="btn-primary">Login</button>`.
7. **Signup link:** `Don't have an account? <a href="/signup">Sign up</a>`, centered, margin-top 1.25rem, color `#64748b`. The link is `#1a237e`, 600, no underline (underline on hover).

#### 5.3.4 Form Controls

```css
.form-group { margin-bottom: 1.1rem; }
.form-group label {
  display: block; margin-bottom: 0.4rem;
  font-size: 0.82rem; font-weight: 600; color: #475569;
}
.form-group input {
  width: 100%; padding: 0.75rem 0.9rem;
  font: inherit; font-size: 0.9rem; color: #1e293b;
  background: #f8f9ff;
  border: 1.5px solid #c5cae9; border-radius: 8px; outline: none;
}
.form-group input:focus {
  border-color: #3949ab;
  box-shadow: 0 0 0 3px rgba(57,73,171,0.12);
  background: #ffffff;
}
.btn-primary {
  width: 100%; padding: 0.8rem;
  background: #1a237e; color: #ffffff;
  font-size: 1rem; font-weight: 600;
  border: none; border-radius: 8px; cursor: pointer; margin-top: 0.5rem;
}
.btn-primary:hover  { background: #3949ab; }
.btn-primary:active { background: #283593; }
```

#### 5.3.5 Error Message

```css
.error-message {
  display: none;
  background: #fef2f2; border: 1px solid #fecaca; color: #991b1b;
  border-radius: 8px; padding: 0.7rem 0.9rem;
  font-size: 0.85rem; margin-bottom: 1rem;
}
.error-message.visible { display: block; }
```

### 5.4 Signup Page (`signup.html`)

The structure is **identical** to the login page: same header, same `.auth-container` grid, same left-panel gradient, badge, circles, and right-panel styles. Only the copy and fields differ.

| Element | Content |
|---------|---------|
| Badge | `SECURITY LAB` |
| Heading | `Join the Lab` |
| Description | `Create an account to start discovering, exploiting, and fixing real web vulnerabilities.` |
| Bullets | same three items as login |
| Form title | `Create Account` |
| Form subtitle | `Register to get access to the security lab` |
| Fields (in order) | `Username` (`text`, `name="username"`), `Email` (`email`, `name="email"`), `Password` (`password`, `name="password"`), `Confirm Password` (`password`, `name="confirm_password"`). All have `required`. |
| Mismatch message | `<div id="password-error" class="field-error"></div>` placed **directly below** the confirm field input |
| Button | `Create Account` (`.btn-primary`) |
| Bottom link | `Already have an account? <a href="/login">Log in</a>` |
| Form element | `<form method="POST" action="/signup" id="signup-form">` |

```css
.field-error { color: #dc2626; font-size: 0.8rem; margin-top: 0.35rem; min-height: 1em; }
```

When the passwords mismatch, the confirm input also gets `border-color: #dc2626` (class `.input-error`). It is removed when the user edits either password field.

### 5.5 Dashboard (`dashboard.html`)

`<body class="dashboard-body">` with `background: #eef1f8`.

#### 5.5.1 Hero Banner

Placed directly beneath the fixed header, full width.

| Property | Value |
|----------|-------|
| Background | `linear-gradient(135deg, #1a237e 0%, #3949ab 100%)` |
| Color | `#ffffff` |
| Padding | `2.5rem 2rem` |
| Inner layout | `max-width: 1100px; margin: 0 auto; display: flex; justify-content: space-between; align-items: center; gap: 1.5rem;` |

- **Left section:**
  - Title: `Security Lab Dashboard` (main title style, 2rem / 800)
  - Subtitle: `Find, exploit, and understand real web vulnerabilities`, color `#c5cae9`, margin-top 0.35rem
- **Right section:** flex row, `align-items: center; gap: 1rem;`
  - User label: `Logged in as <strong>{{username}}</strong>`, color `#c5cae9`. The `<strong>` is `#ffffff`, 700.
  - Logout button: `<a href="/logout" class="btn-logout">Logout</a>`, `background: rgba(255,255,255,0.15); border: 1px solid rgba(255,255,255,0.3); color: #ffffff; padding: 0.5rem 1.1rem; border-radius: 8px; font-weight: 600; text-decoration: none;`. On hover, the background becomes `rgba(255,255,255,0.25)`.

#### 5.5.2 Content Area

`<main class="dashboard-content">` uses `max-width: 1100px; margin: 0 auto; padding: 2rem;`.

#### 5.5.3 Mission Card

- `background: #ffffff; border-radius: 12px; padding: 1.75rem 2rem; border: 1px solid #e2e8f0; box-shadow: 0 4px 16px rgba(26,35,126,0.10); margin-bottom: 2rem;`
- Section title: `Your Mission` (section title style)
- Description (color `#475569`, margin-top 0.5rem):
  `Hello {{username}}, this application contains 8 intentional security vulnerabilities. Your task is to find each one, exploit it, and understand how to mitigate it.`

#### 5.5.4 "Vulnerabilities to Discover"

- Header: `<h3 class="section-label">Vulnerabilities to Discover</h3>` (uppercase micro-header, §5.1.2), margin-bottom 1rem.
- Grid: `display: grid; grid-template-columns: repeat(2, 1fr); gap: 1rem; margin-bottom: 2rem;`
- Card (`.vuln-card`): `background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 1.1rem 1.25rem;`. Hover applies the card-hover shadow and `transform: translateY(-2px)`.
- Card content: a tag pill (`.tag .tag-<type>`), a card title (card title style, margin `0.6rem 0 0.3rem`), and a description (0.85rem, `#475569`).
- Pill base: `display: inline-block; padding: 0.2rem 0.6rem; border-radius: 6px; font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;`

**Tag colors:**

| Tag class | Label | Background | Text |
|-----------|-------|------------|------|
| `.tag-sqli` | SQLi | `#fef3c7` (yellow) | `#92400e` |
| `.tag-xss` | XSS | `#fee2e2` (red) | `#991b1b` |
| `.tag-session` | Session | `#ede9fe` (purple) | `#5b21b6` |
| `.tag-brute` | Brute Force | `#ffedd5` (orange) | `#9a3412` |
| `.tag-crypto` | Crypto | `#dcfce7` (green) | `#166534` |
| `.tag-exposed` | Exposed | `#dbeafe` (blue) | `#1e40af` |
| `.tag-csrf` | CSRF | `#fce7f3` (pink) | `#9d174d` |

**Card content (in this order, left-to-right, top-to-bottom):**

| # | Tag | Title | Description |
|---|-----|-------|-------------|
| 1 | SQLi | SQL Injection | Bypass the login form without knowing a password. |
| 2 | XSS | Stored XSS | Make a script run every time your username is displayed. |
| 3 | XSS | Reflected XSS | Craft a link that runs a script when it is opened. |
| 4 | Session | Session Hijacking | Reuse another user's session to access their dashboard. |
| 5 | Crypto | Weak Password Storage | Recover plaintext passwords from their stored hashes. |
| 6 | Exposed | Exposed Database | Obtain the application's database without logging in. |
| 7 | Brute Force | No Rate Limiting | Guess credentials with unlimited automated attempts. |
| 8 | CSRF | Cross-Site Request Forgery | Trigger actions from another site on a user's behalf. |

#### 5.5.5 Process Steps

- Container: `display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem;`
- Step card (`.step-card`): `background: #1a237e; color: #ffffff; border-radius: 10px; padding: 1.4rem; display: flex; gap: 0.9rem; align-items: flex-start;`
- Numbered badge (`.step-number`): `width: 34px; height: 34px; border-radius: 50%; background: rgba(255,255,255,0.15); border: 1px solid rgba(255,255,255,0.3); display: flex; align-items: center; justify-content: center; font-weight: 800; flex-shrink: 0;`
- Title: card title style, colored `#ffffff`. Description: 0.85rem, `#c5cae9`.

| # | Title | Description |
|---|-------|-------------|
| 1 | Find | Read the source code and locate each vulnerability. |
| 2 | Exploit | Use the running app to prove the flaw is real. |
| 3 | Mitigate | Fix the code and verify the attack no longer works. |

### 5.6 Responsive Behavior

| Breakpoint | Changes |
|------------|---------|
| `> 900px` (desktop) | Auth pages use the 50/50 split-screen. Dashboard grid has 2 columns and steps have 3 columns. |
| `≤ 900px` | `.auth-container { grid-template-columns: 1fr; }`. The left panel stacks **above** the form with padding `2rem 1.5rem`, and its heading drops to 1.6rem. The right panel uses padding `2rem 1.5rem`. |
| `≤ 768px` | Vulnerability grid becomes `1fr` (single column). Process steps become `1fr` (stacked vertically). The hero inner layout becomes `flex-direction: column; align-items: flex-start;`, and the hero title drops to 1.6rem. Header logos shrink to `40px × 40px` with gap `0.5rem`, the header uses padding `0 1rem`, and the app title drops to 1rem with the `<span>` hidden. |
| `≤ 480px` | Header logos are `32px × 32px`. Content padding is `1.25rem`. |

---

## 6. Form Specifications

### 6.1 Registration Form

| Field | `name` | Type | Required (HTML) | Sent to server | Used by server |
|-------|--------|------|-----------------|----------------|----------------|
| Username | `username` | text | yes | yes | yes |
| Email | `email` | email | yes | yes | yes |
| Password | `password` | password | yes | yes | yes |
| Confirm Password | `confirm_password` | password | yes | yes | **no** (ignored) |

- **Submission:** standard browser form POST to `/signup`, not fetch.
- **Client-side confirmation:** a `submit` listener compares the two password values with exact string equality. On mismatch it calls `preventDefault()`, sets `#password-error` text to `Passwords do not match`, and adds `.input-error` to the confirm input. An `input` listener on both password fields clears the message.
- **Server responses:**

| Outcome | Status | Body |
|---------|--------|------|
| Success | 303 | Redirect to `/login` |
| Any required field empty | 400 | HTML: `<p>All fields are required</p><a href="/signup">Back to signup</a>` |
| Duplicate username | 400 | HTML: `<p>Username already exists</p><a href="/signup">Back to signup</a>` |
| Other database error | 500 | HTML: `<p>Registration failed: {sqlite error text}</p><a href="/signup">Back to signup</a>` |

### 6.2 Login Form

| Field | `name` | Type | Required (HTML) |
|-------|--------|------|-----------------|
| Username | `username` | text | yes |
| Password | `password` | password | yes |

- **Submission:** async `fetch('/login', {method: 'POST', body: new FormData(form)})`. The page never reloads during submission.
- While a request is in flight, the button is disabled and its label is `Signing in...`. Both are restored when the response arrives.
- **Server responses** (all `application/json`):

| Outcome | Status | Body |
|---------|--------|------|
| Success | 200 | `{"success": true, "redirect": "/welcome"}` |
| Empty username or password | 400 | `{"success": false, "message": "Username and password are required"}` |
| No matching user | 401 | `{"success": false, "message": "Invalid username or password"}` |
| Database error | 500 | `{"success": false, "message": "Database error: {sqlite error text}"}` |

- **Client handling:** the client branches on `data.success`, not on the HTTP status. On success it sets `window.location.href = data.redirect`. On failure it shows `data.message` in `#error-message` (adds `.visible`) and clears the password input.

---

## 7. Validation Rules

| Context | Rule | Enforced where | Failure result |
|---------|------|----------------|----------------|
| Registration | `username` required (non-empty after `strip()`) | Browser `required` + server | 400 HTML "All fields are required" |
| Registration | `email` required (non-empty after `strip()`) | Browser `required` + `type=email` + server (presence only; format not checked server-side) | 400 HTML "All fields are required" |
| Registration | `password` required (non-empty; not stripped) | Browser `required` + server | 400 HTML "All fields are required" |
| Registration | `password == confirm_password` | **Client only** | Inline red message, no submit |
| Registration | `username` unique | **Database `UNIQUE` constraint only**. There is no pre-check `SELECT`. | `sqlite3.IntegrityError` → 400 HTML "Username already exists" |
| Login | `username` required | Browser + server | 400 JSON |
| Login | `password` required | Browser + server | 400 JSON |
| Search | `q` present and non-empty after `strip()` | Server | 400 HTML "Search query is required" |

Server-side form parameters are declared with an empty-string default (`Form("")` / `Query("")`). Missing fields therefore reach the application's own validation above, not the framework's automatic 422 response.

No length limits, character restrictions, or email format checks are applied server-side.

---

## 8. Session State Model

### 8.1 Stored Values

| Key | Type | Source |
|-----|------|--------|
| `user_id` | int | `users.id` of the matched row |
| `username` | str | `users.username` of the matched row |
| `email` | str | `users.email` of the matched row |

No other keys are written. `user_id` alone decides whether the user is authenticated (RB-07). `username` is used for dashboard substitution. `email` is stored but not displayed.

### 8.2 Lifecycle

| Phase | Trigger | Behavior |
|-------|---------|----------|
| Creation | Successful `POST /login` | All three keys are written. A new signed `session` cookie is set on the JSON response. Any previous session values are overwritten. |
| Usage | `GET /welcome` | Read-only: check `user_id`, read `username`. The session is not modified, extended, or re-validated against the DB. |
| Destruction | `GET /logout` | `session.clear()`. The cookie is reissued with an empty payload, or deleted by the middleware. |
| Expiry | Middleware default max-age | The browser drops the cookie and the user is unauthenticated. |

A session cookie whose signature fails verification (tampered, corrupted, or signed with another key) is treated by the middleware as an **empty session**. No error is raised.

---

## 9. Data Lifecycle Rules

| Rule | Behavior |
|------|----------|
| DL-01 Creation | A user row is created only by a successful `POST /signup`. |
| DL-02 No modification | No workflow updates username, email, or password after creation. |
| DL-03 No deletion | No workflow deletes a user. Data is removed only by deleting the database file manually. |
| DL-04 No recovery | No password reset, email verification, or account recovery workflow exists. |
| DL-05 Seeding | No users are seeded at startup. A fresh database is empty. |

---

## 10. Success Paths

**SP-01 — Registration**
`GET /signup` → fill all four fields with matching passwords and a new username → `POST /signup` → row inserted → `303 /login` → login page shown.

**SP-02 — Login**
`GET /login` → enter valid credentials → fetch `POST /login` → `200 {"success": true, "redirect": "/welcome"}` with session cookie set → browser navigates to `/welcome`.

**SP-03 — Dashboard**
`GET /welcome` with a valid session → template read from disk → every `{{username}}` replaced → `200` HTML showing the username in the hero banner and mission card.

**SP-04 — Logout**
Click **Logout** → `GET /logout` → session cleared → `303 /login` → login page shown. A later `GET /welcome` redirects to `/login`.

---

## 11. Alternate Paths

**AP-01 — Duplicate username**
`POST /signup` with a username that already exists → `IntegrityError` → `400` HTML "Username already exists". No row is created and no redirect happens.

**AP-02 — Invalid credentials**
`POST /login` with a wrong password or unknown username → `401 {"success": false, "message": "Invalid username or password"}` → message shown inline and password cleared. The page stays on `/login` and no session is created.

**AP-03 — Unauthorized dashboard**
`GET /welcome` with no session, a cleared session, or an invalid cookie → `303 /login`.

**AP-04 — Empty search**
`GET /search` or `GET /search?q=` or `GET /search?q=%20%20` → `400` HTML "Search query is required". No database query runs.

---

## 12. Edge Cases

| ID | Case | Expected behavior |
|----|------|-------------------|
| EC-01 | Register with an existing username | Same as AP-01. Comparison is exact and case-sensitive (SQLite default `BINARY` collation), so `Alice` and `alice` are different users. |
| EC-02 | Empty registration data (fields blank or missing, bypassing the browser `required`) | `400` HTML "All fields are required". No insert is attempted. |
| EC-03 | Empty login data (bypassing the browser) | `400` JSON "Username and password are required". No query is executed. |
| EC-04 | Missing session (no cookie) on `/welcome` | `303 /login`. |
| EC-05 | Corrupted or tampered session cookie | The middleware treats it as an empty session → behaves as EC-04. No 500 error. Session-dependent pages do not crash. |
| EC-06 | Template file missing from `frontend/templates/` | The affected route returns `500` HTML `Template not found: {name}`. Other routes keep working. Restoring the file fixes the route without a restart. |
| EC-07 | Database file missing (deleted at runtime) | The next DB-touching request recreates the file and table through `get_db()` (RB-02) and proceeds. Previous users are gone. Signup works and login for old users returns 401. |
| EC-08 | Application restart | All users persist (RB-03). Existing session cookies stay valid across restarts, because the signing key does not change, so a logged-in browser keeps dashboard access without logging in again. |

---

## 13. Business Rules

| ID | Rule |
|----|------|
| BR-01 | **Authentication depends solely on the session.** The presence of `user_id` in the signed session cookie is the only authentication check. The DB is not consulted after login. |
| BR-02 | **The dashboard requires runtime substitution.** `dashboard.html` is never served raw. It is always passed through `{{username}}` replacement with the session's username. |
| BR-03 | **User records are immutable after creation.** No update or delete paths exist (DL-02, DL-03). |
| BR-04 | **Login and registration use different response formats.** Registration uses a form POST that gets an HTML or redirect response. Login uses a fetch POST that gets a JSON response, and the client performs the redirect. |
| BR-05 | **Template updates are visible without a restart.** Templates are read from disk on every request (RB-05). |
| BR-06 | **The DB constraint is the primary uniqueness mechanism.** Username uniqueness is enforced only by the `UNIQUE` constraint and detected by catching `sqlite3.IntegrityError`. The application never checks with a prior `SELECT`. |

---

## 14. Rebuild Requirements

A compatible implementation MUST reproduce all of the following:

1. The database file and table are created on startup with idempotent DDL, and they are recreated on demand if the file is deleted at runtime.
2. Data persists across restarts. There is no seeding and no reset on boot.
3. `frontend/static` is served at `/static` from the moment the server accepts connections.
4. Every template is read from disk on every request, with no caching and no template engine.
5. Dashboard HTML has all `{{username}}` tokens replaced with the raw session username before it is sent.
6. Authentication is determined only by `user_id` in the signed session.
7. Session keys are exactly `user_id`, `username`, `email`, populated from the DB row on login.
8. `GET /` redirects to `/signup`.
9. Registration is a standard form POST and returns a 303 to `/login` on success or an HTML error (400/500) on failure, with the exact messages in §6.1.
10. Registration password confirmation happens client-side only, with the inline message `Passwords do not match` and no reload.
11. Username uniqueness is detected only through the DB constraint (`IntegrityError`).
12. Login is a fetch POST with JSON responses exactly as in §6.2, and the client redirects using `data.redirect`.
13. Login failures are shown inline without a page reload, and the password field is cleared.
14. `/welcome` without a session returns 303 to `/login`.
15. `/logout` clears the session and returns 303 to `/login`.
16. `/search` performs a case-insensitive substring match on username OR email, returns the HTML structure in FR-05, returns "No users found" for zero matches, and returns 400 for an empty or missing `q`.
17. A missing template returns a 500 HTML message and does not crash the process.
18. A corrupted session cookie degrades to unauthenticated with no error.
19. All visual values in §5 match: colors, typography scale, radii, shadows, header geometry, split layout, gradients, circles, tag colors, card and step content, and responsive breakpoints.
20. All copy text in §5 is reproduced verbatim.

---

## 15. Acceptance Criteria

**AC-01 — Registration**
Given a username that does not exist, when the user submits the signup form with all fields filled and matching passwords, a new row exists in the database with an MD5-hex password value and the browser lands on `/login`. With mismatched passwords, no request is sent and `Passwords do not match` appears under the confirm field.

**AC-02 — Login**
Given a registered user, submitting correct credentials returns `{"success": true, "redirect": "/welcome"}`, sets a `session` cookie, and navigates to `/welcome` without a full-page form post. Wrong credentials show `Invalid username or password` inline, and the URL stays `/login`.

**AC-03 — Dashboard**
With a valid session, `/welcome` returns 200 and the HTML contains the session username in place of every `{{username}}` token, with no literal `{{username}}` left. Without a session it returns 303 to `/login`.

**AC-04 — Logout**
After `GET /logout`, the response is 303 to `/login`, and a following `GET /welcome` using the browser's updated cookie jar returns 303 to `/login`.

**AC-05 — Search**
`/search?q=<substring>` returns 200 HTML listing every user whose username or email contains the substring (case-insensitive), formatted `{username} ({email})`. A query with no matches shows `No users found`. An empty or missing `q` returns 400.

**AC-06 — Persistence**
After registering a user and restarting the server, the user can log in successfully. After deleting the DB file while the server runs, signup succeeds without a restart.

---

## 16. Test Cases

| ID | Scenario | Steps | Expected result |
|----|----------|-------|-----------------|
| TC-01 | Root redirect | `GET /` | 3xx redirect to `/signup` |
| TC-02 | Signup page served | `GET /signup` | 200, HTML contains a form with fields `username`, `email`, `password`, `confirm_password` |
| TC-03 | Successful registration | `POST /signup` with `alice` / `alice@lab.test` / `pass123` | 303, `Location: /login`; row `alice` exists; password column = `md5("pass123")` hex |
| TC-04 | Duplicate username | Repeat TC-03 | 400, body contains `Username already exists`; row count unchanged |
| TC-05 | Empty registration fields | `POST /signup` with `username=""` (others filled), then with no fields | 400 both times, body contains `All fields are required` |
| TC-06 | Client password mismatch | In browser: fill signup with `pass123` / `pass124`, submit | No network request; `#password-error` shows `Passwords do not match`; URL unchanged |
| TC-07 | Successful login | `POST /login` with `alice` / `pass123` | 200 JSON `{"success": true, "redirect": "/welcome"}`; `Set-Cookie: session=...` present |
| TC-08 | Invalid credentials | `POST /login` with `alice` / `wrong` | 401 JSON `success: false`, message `Invalid username or password`; no session cookie set |
| TC-09 | Empty login fields | `POST /login` with `username=""`, `password=""` | 400 JSON, message `Username and password are required` |
| TC-10 | Dashboard with session | Login as `alice`, `GET /welcome` | 200; body contains `alice` in hero and mission card; no literal `{{username}}` |
| TC-11 | Dashboard without session | Fresh client, `GET /welcome` | 303, `Location: /login` |
| TC-12 | Logout | Login, `GET /logout`, then `GET /welcome` | First: 303 to `/login`; second: 303 to `/login` |
| TC-13 | Search matches | Register `alice` and `bob` (`bob@lab.test`); `GET /search?q=LAB` | 200; both users listed as `<li>name (email)</li>`; heading `Search results for: LAB` |
| TC-14 | Search empty / no match | `GET /search?q=`; `GET /search`; `GET /search?q=zzz` | 400, 400, then 200 with `No users found` |
| TC-15 | Persistence and recovery | (a) Register, restart server, log in. (b) Delete DB file while running, `POST /signup` new user. (c) Send `GET /welcome` with a garbage `session` cookie. (d) Rename `dashboard.html`, log in, `GET /welcome`. | (a) Login 200 success. (b) 303 to `/login`; file recreated. (c) 303 to `/login`, no 500. (d) 500 `Template not found: dashboard.html`; restoring the file restores 200 without a restart. |

---

## 17. Documentation Gaps

| ID | Topic | What the docs say | Implementation reality / decision |
|----|-------|-------------------|-----------------------------------|
| GAP-01 | **Login response format** | PRD FR-2 and TDD §3.3.2 step 9 say login "redirects to `/welcome`". TDD §3.1.3 lists `login()` output as "RedirectResponse or JSONResponse", and TDD §3.2.1 says login is "client-side AJAX". | A server redirect is incompatible with a fetch-based form that must show errors inline. **Decision:** login always returns JSON (§6.2), and the client performs the navigation. The "redirect" in the docs is a client-side redirect. |
| GAP-02 | **Header logo count** | The design requirement is three organizational logos (54×54) in the header. TDD §3.2.1 names only two organizations (PUCIT, LogixZone), and `frontend/static/images/` contains only `PUCIT_Logo.png` (321×360) and `logixzone-logo.png` (145×143). | **The third logo asset is missing.** The layout reserves three 54×54 slots. Until the third image is supplied, the header renders the two available logos. Action: obtain the third logo file and its alt text. |
| GAP-03 | **Project layout and runtime** | TDD §6.5 and §11.2 place code under `backend/app/` with `backend/pyproject.toml` and run `python app/main.py`. Both documents state Python 3.9+. | This repository has `pyproject.toml` and `uv.lock` at the **repository root** with `requires-python >= 3.14`, and `frontend/templates/` does not exist yet. **Decision:** the application package lives at the repository root level beside `frontend/`, templates are created under `frontend/templates/`, the DB file (`vulnerable_app.db`) is resolved relative to the repository root rather than the process working directory, and the minimum runtime is the one pinned in `pyproject.toml`. |
| GAP-04 | **Undocumented error and edge behavior** | Neither document defines the response for empty search queries, empty form fields, missing templates, DB files deleted at runtime, or the `/search` output markup and matching rules (beyond "username and email"). TDD §3.1.3 only says there is "no input validation beyond checking fields are non-null". | **Decision:** behavior is defined in FR-04, FR-05, §6, §7, and EC-02 to EC-07 of this document (400 for empty input, 500 for a missing template, on-demand DB recreation, case-insensitive substring search, specific markup and messages). These choices are new and must be treated as the reference for tests. |
