"""Privacy policy and terms, rendered with the operator's details.

These pages describe what this software actually does. They are a starting point, not legal advice:
anyone who runs a public copy should have them reviewed for their own situation.
"""
from __future__ import annotations

from html import escape

from .config import Settings

TERMS_VERSION = "2026-12-20"

_STYLE = """body{font:16px/1.6 system-ui,sans-serif;max-width:720px;margin:32px auto;padding:0 16px;color:#1f2328}
h1{font-size:28px}h2{font-size:19px;margin-top:28px}a{color:#2f6f4f}.muted{color:#667085}"""


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)} - Chess Tutor</title><style>{_STYLE}</style></head><body>"
            f"<p><a href='/'>Back to Chess Tutor</a></p><h1>{escape(title)}</h1>"
            f"<p class=muted>Last updated {TERMS_VERSION}</p>{body}</body></html>")


def _contact(s: Settings) -> str:
    return (f"<a href='mailto:{escape(s.privacy_email)}'>{escape(s.privacy_email)}</a>" if s.privacy_email
            else "the contact details given where you were invited to this service")


def render_privacy(s: Settings) -> str:
    op = escape(s.operator_name)
    llm = ("When a note or explanation is written by an AI model, we send that model structured analysis data: positions, "
           "moves, counts and the names of mistake themes. We do not send student usernames, coach emails or notes. "
           "The default provider is Anthropic. If a coach adds their own API key, the data goes to that key's provider "
           "under the coach's own account.")
    return _page("Privacy policy", f"""
<p>Chess Tutor is run by {op}. It helps chess coaches find patterns in their students' games and assign practice.
This page explains what it stores and why.</p>

<h2>What we collect</h2>
<p><b>About coaches:</b> your email address, and your name if you sign in with Google or GitHub. We also keep sign-in
records (a session token and the times of sign-in emails) so that sign-in works and abuse can be limited.</p>
<p><b>About students:</b> the chess.com username a coach enters, and that player's public games and clock times from
chess.com's public data service. From those we derive analysis, mistake patterns and practice positions. We also store
the moves a student plays when working an assignment, and any notes the coach writes.</p>
<p>Students do not create accounts, and we do not ask them for an email address, name or any other personal detail.
The assignment page a student opens has no sign-in and no tracking.</p>

<h2>What we do not do</h2>
<p>We do not sell personal data. We do not run advertising or analytics trackers. The only cookies are a sign-in
cookie for coaches and a short-lived cookie used during Google or GitHub sign-in.</p>

<h2>AI-written feedback</h2>
<p>{escape(llm)}</p>

<h2>Services that help us run this</h2>
<p>Our hosting provider stores the data. Google or GitHub verify your identity if you choose those sign-in options.
An email service delivers sign-in links. chess.com is the source of game data. An AI provider writes feedback, as
described above. These providers process data only to provide their service to us.</p>

<h2>How long we keep it</h2>
<p>We keep a coach's data until the coach deletes it. Deleting a student in the app removes that student's games,
analysis, practice results and assignments from the live service immediately. Deleting your account removes your
account and everything under it. Backups kept by our hosting provider may hold copies for a limited time afterward
before they are overwritten.</p>

<h2>Your choices</h2>
<p>Every coach can download all their data and delete their account from the Account page. If you are a student or a
parent or guardian and want information removed, ask your coach, or contact {_contact(s)} and we will help.
Depending on where you live, you may have further rights, such as access, correction and deletion. We will honor
those requests.</p>

<h2>Children</h2>
<p>Many students are young. Chess Tutor is a tool for coaches, and the coach decides whether to add a student. We do
not collect personal information directly from children beyond what is public on chess.com and the moves played in an
assignment. Coaches must have permission from the student, or from a parent or guardian for a minor, as described in
the terms.</p>

<h2>Security</h2>
<p>Data travels over encrypted connections. Each coach's data is stored in its own separate database. Coaches' own API
keys are encrypted at rest and are never shown again after they are saved.</p>

<h2>Changes and contact</h2>
<p>If this policy changes in a way that matters, we will ask coaches to review it again. Questions go to {_contact(s)}.</p>
""")


def render_terms(s: Settings) -> str:
    op = escape(s.operator_name)
    law = (f"<h2>Governing law</h2><p>These terms are governed by the laws of {escape(s.governing_law)}.</p>"
           if s.governing_law else "")
    return _page("Terms of use", f"""
<p>These terms are between you and {op}. By using Chess Tutor as a coach you agree to them.</p>

<h2>Who this is for</h2>
<p>Coaches use Chess Tutor to review their students' games and assign practice. You must be at least 18 to create a
coach account.</p>

<h2>Permission to use students' data</h2>
<p>When you add a student, you confirm that you have the right to do so: you have the student's permission, or
the permission of their parent or guardian if the student is under 18, to analyse their chess.com games and keep
the results in this service, and to share assignment links with them. You are responsible for keeping assignment
links to the people they are meant for. You will remove a student when asked.</p>

<h2>Acceptable use</h2>
<p>Do not use the service to harass anyone, to break the law, to attack or overload the service, or to access another
coach's data. Do not use it to build a profile of anyone who has not agreed to be coached by you.</p>

<h2>The analysis is a tool, not a guarantee</h2>
<p>Analysis, mistake labels and feedback are produced by a chess engine, heuristics and AI models. They can be wrong.
Use your own judgment as a coach. The service is provided as is, without warranties, and may change or be
unavailable at times.</p>

<h2>AI usage</h2>
<p>Each coach has a monthly allowance of AI-written feedback. A coach may add their own API key to go beyond it. If
you add a key, you are responsible for the charges your provider makes. You can remove the key at any time.</p>

<h2>Your data</h2>
<p>You own your data. You can download it and delete your account at any time. We may suspend accounts that break
these terms. The software itself is open source under the GNU GPL, version 3 or later.</p>

<h2>Liability</h2>
<p>To the extent the law allows, {op} is not liable for indirect or consequential losses arising from use of the
service, and total liability is limited to the amount you paid in the previous twelve months, or zero if you paid
nothing.</p>
{law}
<h2>Changes</h2>
<p>If these terms change in a way that matters, we will ask you to accept them again.</p>
""")
