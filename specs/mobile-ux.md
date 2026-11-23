# Mobile UX v2.2
Companion to master v2.2 and mobile.openapi.yaml. Expo Router route names below are logical, not a pinned SDK layout. Accessibility: labeled controls, screen-reader order, scalable text, reduced motion, errors announced, no color-only states.

## Screens and transitions
| Screen/testID prefix | Interaction and API | Loading/error/offline behavior |
|---|---|---|
| Sign in / auth | OIDC provider; protected navigation; server remains authority | Cancel/retry; no network means no new sign-in |
| Dashboard / home | GET policies, GET claims; continue cached session or report loss | Skeleton, retry banner, timestamped cache; show local queued submissions separately |
| New claim / intake.start | Select policy, peril/date/emergency; POST sessions | Emergency shows immediate safety guidance, not coverage promise; unauthorized/missing policy handoff |
| Chat / intake.chat | POST messages; GET session; SSE committed messages | Seven typed widgets from API union; optimistic user turn dedup by clientTurnId; reconnect cursor; expired cursor refetch; chat unavailable offline |
| Evidence / evidence | Session upload before claim; claim upload afterward; GET evidence status | Camera/gallery/files; validate/convert supported format; local queue→uploading→scanning→accepted/rejected; permission denial alternative; complete-file retry |
| Review / review | Summary revision, required evidence status, included optional manifest, editable fields | Required rejected file blocks submit; edit invalidates attestation; optional excluded uploads visibly listed |
| Submit / submit | Persist immutable manifest+revision+attestation and key, then dispatch POST claims | Offline queued intent; required uploads precede submit; no server claim reference until acknowledged; duplicate taps reuse intent |
| Claims / claims | Paginated GET claims | Active/resolved filters local in MVP; cache plus local outbox; recover server claims, not unsynced files after reinstall |
| Claim detail / detail | GET claim timeline; requests and evidence list | Generic processing/review/needs-info/resolved only; no fraud score or error stack; poll on foreground, push is a hint |
| Request / request | GET requests; evidence capture or continuation session chat; POST fulfill | Show why and required items; completion only after server verifies accepted evidence/answers; idempotent retry |
| Outcome / outcome | GET outcome | Human-approved summary, up to two highlighted clauses and full rationale access; no payment timing promise; questions go to human support |
| Profile/policy / profile | GET policies; identity display from auth claims | Read-only policy; no unsupported edit features |
| Settings / settings | PUT device registration/preferences; DELETE on sign-out | Push denial doesn't block claims; backend remains source of preferences |
| Notifications / notifications | GET notifications; PUT read | Generic in-app event mirror even without push; refresh fallback; deep links validate auth/ownership |

## Message widgets
text→bubble; option_select→choice chips; date_input→date picker; amount_input→currency input; evidence_request→slot checklist; summary_card→revisioned review; handoff_notice→generic review banner. Server persists user turns and complete agent messages. Token previews optional/ephemeral, never used as resume cursor or attestation source.

## Critical flows
1. Capture while offline on existing session → app-private file and outbox → foreground network → session upload → scan accepted → submit frozen summary → server claimId.
2. Response lost after submit → unchanged key replay → same claim → local mapping and sent status committed together.
3. Agent or partner unavailable → claim stays reviewable; customer sees generic review, adjuster sees cause.
4. Additional evidence → new version/event → stale decision approval invalidated → fresh human approval.
5. Switch account → stop worker and remove access to previous account drafts; do not forward queued requests under new login.
No resumable offsets, no true offline AI, no guarantee of background delivery. Missing EXIF/location is not presented as suspicious.

## Stable test anchors
home.report, intake.start.continue, intake.chat.send, evidence.capture, evidence.retry, evidence.accepted, review.attest, submit.confirm, submit.queued, detail.requests, request.fulfill, outcome.summary. Add resource IDs as suffixes, never array indices. Mandatory tests: kill/reopen, 401 refresh failure, offline capture, upload rejection, lost ACK, double tap, cross-account switch, push denied, foreign-tenant deep link, stale attestation.

## Adjuster web companion
Inbox filters review cause including system failure; package shows coverage/complexity/fraud separately; evidence viewer includes provenance uncertainty; decision bar enforces current revision and role; audit viewer shows all configuration versions; request action creates continuation session or evidence slots. Full web wire API is outside this mobile OpenAPI, but human approval is mandatory and must be implemented in vertical-slice backend tests.
