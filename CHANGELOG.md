# Changelog

## [0.50.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.49.0...v0.50.0) (2027-01-01)


### Features

* **backend:** The retention sweep deletes past Google busy times and expired OAuth attempts (ZIF-317) ([#533](https://github.com/fjcloudaiconsulting/ziftbook/issues/533)) ([74155bd](https://github.com/fjcloudaiconsulting/ziftbook/commit/74155bd3dfbe5136c95f668ee2e2035fac552220))
* **backend:** warn about guesses at an admin's password on business sign-in (ZIF-249) ([#522](https://github.com/fjcloudaiconsulting/ziftbook/issues/522)) ([83bee1c](https://github.com/fjcloudaiconsulting/ziftbook/commit/83bee1c7368f6ea247336105289327bf4dba3904))
* **backend:** Warn when the client history walk is slow (ZIF-257) ([#527](https://github.com/fjcloudaiconsulting/ziftbook/issues/527)) ([cc799bb](https://github.com/fjcloudaiconsulting/ziftbook/commit/cc799bbbc9298f9b89464085691cf45fe98f5147))


### Bug Fixes

* **auth:** Tell a platform admin without a business to use the admin sign-in (ZIF-251) ([#528](https://github.com/fjcloudaiconsulting/ziftbook/issues/528)) ([f5a8106](https://github.com/fjcloudaiconsulting/ziftbook/commit/f5a810625dcf056a092a10f8d27dac56a089249d))
* **backend:** Count guesses at an admin's password over every route for the warning (ZIF-315) ([#537](https://github.com/fjcloudaiconsulting/ziftbook/issues/537)) ([d50bbd7](https://github.com/fjcloudaiconsulting/ziftbook/commit/d50bbd7816d3fc5ea2d2204e03e0faa25b442085))
* **backend:** Invite acceptance spends the sign-in attempts per address (ZIF-248) ([#521](https://github.com/fjcloudaiconsulting/ziftbook/issues/521)) ([fc0bf7d](https://github.com/fjcloudaiconsulting/ziftbook/commit/fc0bf7d54b959905bccc8d378dcfd7cfda5ccf9d))
* **ci:** scan cross-read tests recursively and narrow the route mapping (ZIF-303) ([#524](https://github.com/fjcloudaiconsulting/ziftbook/issues/524)) ([925c52f](https://github.com/fjcloudaiconsulting/ziftbook/commit/925c52ff9e1c9b93931dda0be42fcff155e174f1))
* **deps:** update dependency fastapi to v0.168.5 ([#516](https://github.com/fjcloudaiconsulting/ziftbook/issues/516)) ([92a7a30](https://github.com/fjcloudaiconsulting/ziftbook/commit/92a7a30e9646c6e341d514fc995d5deecfa16def))
* **deps:** update dependency uvicorn to v0.58.0 ([#539](https://github.com/fjcloudaiconsulting/ziftbook/issues/539)) ([7d13875](https://github.com/fjcloudaiconsulting/ziftbook/commit/7d13875e3b159f2fa138e147e62b358bc66424cc))
* **deps:** update npm non-major ([#517](https://github.com/fjcloudaiconsulting/ziftbook/issues/517)) ([8e84edf](https://github.com/fjcloudaiconsulting/ziftbook/commit/8e84edf80b18b7b3297d590769de9d856d064d9f))
* **web:** Console banner slot, inline banner links and one .body class (ZIF-305) ([#523](https://github.com/fjcloudaiconsulting/ziftbook/issues/523)) ([0b39c98](https://github.com/fjcloudaiconsulting/ziftbook/commit/0b39c98c59d49b9de9fda0ec7f5208315ca99e25))

## [0.49.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.48.0...v0.49.0) (2026-12-19)


### Features

* **backend:** calendar account identity in its own envelope, erased at disconnect (ZIF-65) ([#512](https://github.com/fjcloudaiconsulting/ziftbook/issues/512)) ([f454f12](https://github.com/fjcloudaiconsulting/ziftbook/commit/f454f1247d600bbf851c48b4667e56ac1578ca5d))
* **backend:** calendar disconnections in the erasure ledger, reapplied after a restore (ZIF-65) ([#514](https://github.com/fjcloudaiconsulting/ziftbook/issues/514)) ([4ac76f3](https://github.com/fjcloudaiconsulting/ziftbook/commit/4ac76f3471e618a52d0504b7f26683f8b5a86e0f))


### Bug Fixes

* **deps:** patch semver ReDoS (GHSA-rfgr-cjwv-66j6) in frontend and landing ([#511](https://github.com/fjcloudaiconsulting/ziftbook/issues/511)) ([7f233af](https://github.com/fjcloudaiconsulting/ziftbook/commit/7f233af377f32ae9f6eaf5de3cb5e9e21659077c))
* **deps:** update dependency fastapi to v0.168.0 ([#506](https://github.com/fjcloudaiconsulting/ziftbook/issues/506)) ([85526d5](https://github.com/fjcloudaiconsulting/ziftbook/commit/85526d5915a48a792769e5641663c9dcf75a8bbc))
* **deps:** update dependency uvicorn to v0.57.0 ([#507](https://github.com/fjcloudaiconsulting/ziftbook/issues/507)) ([d75dbe8](https://github.com/fjcloudaiconsulting/ziftbook/commit/d75dbe81fb432cc946f355b1f21903053cf61f3c))
* **deps:** update npm non-major ([#502](https://github.com/fjcloudaiconsulting/ziftbook/issues/502)) ([f01a55d](https://github.com/fjcloudaiconsulting/ziftbook/commit/f01a55de2f7b020aa5ed3891308de7c7cfac2ad3))
* **deps:** update opentelemetry to v1.46.1 ([#508](https://github.com/fjcloudaiconsulting/ziftbook/issues/508)) ([70ffb18](https://github.com/fjcloudaiconsulting/ziftbook/commit/70ffb18835a116721b3de31ecb59bafec1390f83))
* **deps:** update python non-major ([#503](https://github.com/fjcloudaiconsulting/ziftbook/issues/503)) ([d985684](https://github.com/fjcloudaiconsulting/ziftbook/commit/d9856845b650f3604234b512385730ec6f816659))

## [0.48.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.47.2...v0.48.0) (2026-12-14)


### Features

* **web:** clients sign in, sign up and see their bookings from the booking page (ZIF-146) ([#367](https://github.com/fjcloudaiconsulting/ziftbook/issues/367)) ([b19a470](https://github.com/fjcloudaiconsulting/ziftbook/commit/b19a470f565311e8d86d5960429b63f49a123c7d))
* **web:** the booking, checkout, manage and account pages enforce their Content-Security-Policy (ZIF-146) ([#360](https://github.com/fjcloudaiconsulting/ziftbook/issues/360)) ([e0dc795](https://github.com/fjcloudaiconsulting/ziftbook/commit/e0dc7956e3880860e5dae3f6361e9c8a98191d19))

## [0.47.2](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.47.1...v0.47.2) (2026-12-14)


### Bug Fixes

* **deps:** override zod to 4.6.6+ for the eslint lint chain ([#496](https://github.com/fjcloudaiconsulting/ziftbook/issues/496)) ([e23419d](https://github.com/fjcloudaiconsulting/ziftbook/commit/e23419d9bf3e1f8aa13067a5119bf663ee55084c))

## [0.47.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.47.0...v0.47.1) (2026-12-08)


### Bug Fixes

* **deps:** update dependency cryptography to v51 ([#491](https://github.com/fjcloudaiconsulting/ziftbook/issues/491)) ([4f38bd1](https://github.com/fjcloudaiconsulting/ziftbook/commit/4f38bd1b2957111be75ef8b684313e06c0df19c6))
* **deps:** update dependency fastapi to v0.165.0 ([#487](https://github.com/fjcloudaiconsulting/ziftbook/issues/487)) ([2787c32](https://github.com/fjcloudaiconsulting/ziftbook/commit/2787c3220be4c4d83ec28fd853e28e7fcf966c65))
* **deps:** update dependency uvicorn to v0.55.0 ([#488](https://github.com/fjcloudaiconsulting/ziftbook/issues/488)) ([0605b53](https://github.com/fjcloudaiconsulting/ziftbook/commit/0605b5318a32cf98129e8bed7a2c0aa01246c3b3))
* **deps:** update npm non-major ([#489](https://github.com/fjcloudaiconsulting/ziftbook/issues/489)) ([e4912b3](https://github.com/fjcloudaiconsulting/ziftbook/commit/e4912b3267b38e2a39b702b9afa4d994aa40cac0))
* **deps:** update opentelemetry ([#490](https://github.com/fjcloudaiconsulting/ziftbook/issues/490)) ([2262dfe](https://github.com/fjcloudaiconsulting/ziftbook/commit/2262dfe5ca858bc7e3ccd060e33464ff7470f64a))
* **deps:** update python non-major ([#484](https://github.com/fjcloudaiconsulting/ziftbook/issues/484)) ([c75d805](https://github.com/fjcloudaiconsulting/ziftbook/commit/c75d805578d148fe1dbdbafce5581b3c98619cee))

## [0.47.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.46.1...v0.47.0) (2026-11-26)


### Features

* **backend:** calendar disconnect and member-removal transitions (ZIF-65) ([#480](https://github.com/fjcloudaiconsulting/ziftbook/issues/480)) ([ef66ab2](https://github.com/fjcloudaiconsulting/ziftbook/commit/ef66ab29218e36c50b8a3c552f65460c38f3a9c7))

## [0.46.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.46.0...v0.46.1) (2026-11-26)


### Bug Fixes

* **web:** Payments tab copy and link on a plan without online payments (ZIF-300) ([#478](https://github.com/fjcloudaiconsulting/ziftbook/issues/478)) ([d24e1df](https://github.com/fjcloudaiconsulting/ziftbook/commit/d24e1df1b9d93ed73dbdc3a6e0e5ea5526287ab6))

## [0.46.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.45.0...v0.46.0) (2026-11-26)


### Features

* **backend:** Google Calendar gateway (ZIF-65) ([#477](https://github.com/fjcloudaiconsulting/ziftbook/issues/477)) ([197ff28](https://github.com/fjcloudaiconsulting/ziftbook/commit/197ff28e1a0bda4e2492220b2ff0466f7b5947a2))

## [0.45.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.44.0...v0.45.0) (2026-11-24)


### Features

* **backend:** calendar connection storage and token encryption (ZIF-65) ([#475](https://github.com/fjcloudaiconsulting/ziftbook/issues/475)) ([5d05f71](https://github.com/fjcloudaiconsulting/ziftbook/commit/5d05f71bbf4c875e12d0da2cdc365a5ddbf3485c))


### Bug Fixes

* **ci:** run both suites for files the other tree's tests read (ZIF-302) ([#473](https://github.com/fjcloudaiconsulting/ziftbook/issues/473)) ([737372a](https://github.com/fjcloudaiconsulting/ziftbook/commit/737372a3a558ede44b7550b5f082bf6f0c4917f9))

## [0.44.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.43.4...v0.44.0) (2026-11-23)


### Features

* **admin:** create businesses with separate owner onboarding (ZIF-297) ([#469](https://github.com/fjcloudaiconsulting/ziftbook/issues/469)) ([2bd4790](https://github.com/fjcloudaiconsulting/ziftbook/commit/2bd47905b4011dffc2ea3a82680240ae41ed175d))
* admins edit plans, the trial, overrides, offers and free plans in the admin console (ZIF-78) ([#458](https://github.com/fjcloudaiconsulting/ziftbook/issues/458)) ([e4c5442](https://github.com/fjcloudaiconsulting/ziftbook/commit/e4c544286a1f16cfd0e3a16a902c9882ea940f41))
* **backend:** a downgrade gives 30 days, then only the plan's places sign in (ZIF-78) ([#457](https://github.com/fjcloudaiconsulting/ziftbook/issues/457)) ([add3c7e](https://github.com/fjcloudaiconsulting/ziftbook/commit/add3c7eed3bfb06c0b4850f8caaa6370e2d86775))
* **backend:** places, payments, deposits, reminders and worker permissions follow the plan (ZIF-78) ([#460](https://github.com/fjcloudaiconsulting/ziftbook/issues/460)) ([7618b7d](https://github.com/fjcloudaiconsulting/ziftbook/commit/7618b7d6fe0c65ee1b00877269487e2f92142c69))
* **backend:** plans, overrides and trials behind one entitlements check with a 402 naming the feature (ZIF-78) ([#456](https://github.com/fjcloudaiconsulting/ziftbook/issues/456)) ([ace5378](https://github.com/fjcloudaiconsulting/ziftbook/commit/ace5378522a7074caf3681c0c0f40f13e19509ad))
* owners subscribe through Stripe Checkout, manage billing in the portal, and Stripe keeps their plan in step (ZIF-79) ([#459](https://github.com/fjcloudaiconsulting/ziftbook/issues/459)) ([7ed4e60](https://github.com/fjcloudaiconsulting/ziftbook/commit/7ed4e609c1a732da4f2b221423497d1112e0e5e1))
* the platform fee follows the plan and the booking's source, and every fee is shown (ZIF-80) ([#461](https://github.com/fjcloudaiconsulting/ziftbook/issues/461)) ([a4fc042](https://github.com/fjcloudaiconsulting/ziftbook/commit/a4fc042ad69eb35b1454b7bad7e73eb12d671840))
* **web:** add day, week and month calendar views (ZIF-294) ([#470](https://github.com/fjcloudaiconsulting/ziftbook/issues/470)) ([adef849](https://github.com/fjcloudaiconsulting/ziftbook/commit/adef84994d39d1efdad8c9cb47b509c057cd2f7c))
* **web:** owners see their plan, trial and fees, and subscribe or manage billing (ZIF-79) ([#462](https://github.com/fjcloudaiconsulting/ziftbook/issues/462)) ([4da65fa](https://github.com/fjcloudaiconsulting/ziftbook/commit/4da65fa3a2e440f16a1eeb6262e2ae5e9eca83b5))


### Bug Fixes

* **backend:** show deposit balance in booking emails (ZIF-293) ([#466](https://github.com/fjcloudaiconsulting/ziftbook/issues/466)) ([6b33821](https://github.com/fjcloudaiconsulting/ziftbook/commit/6b33821ac9ca4e1deb4805c7b5e4be1a7bd324b0))
* **deps:** update npm non-major ([#465](https://github.com/fjcloudaiconsulting/ziftbook/issues/465)) ([ae7cb03](https://github.com/fjcloudaiconsulting/ziftbook/commit/ae7cb03a6d78dbc14412bb63d59118913576aff5))
* **web:** explain plan-gated console controls (ZIF-298) ([#467](https://github.com/fjcloudaiconsulting/ziftbook/issues/467)) ([7539fe9](https://github.com/fjcloudaiconsulting/ziftbook/commit/7539fe9cdd78b4fd0d9e4d51b363e330132a1a87))

## [0.43.4](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.43.3...v0.43.4) (2026-11-19)


### Bug Fixes

* **deps:** update dependency fastapi to v0.162.7 ([#451](https://github.com/fjcloudaiconsulting/ziftbook/issues/451)) ([dfae3e9](https://github.com/fjcloudaiconsulting/ziftbook/commit/dfae3e92480eabfc2b82d5f007b7d2229df39e64))
* **deps:** update dependency stripe to v17 ([#454](https://github.com/fjcloudaiconsulting/ziftbook/issues/454)) ([89080ee](https://github.com/fjcloudaiconsulting/ziftbook/commit/89080ee1e60031d0c027165d1154fe2abb731e9c))
* **deps:** update python non-major ([#452](https://github.com/fjcloudaiconsulting/ziftbook/issues/452)) ([62f04ba](https://github.com/fjcloudaiconsulting/ziftbook/commit/62f04ba4433b931f812b769abb62144c87aed7c5))

## [0.43.3](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.43.2...v0.43.3) (2026-11-18)


### Bug Fixes

* **deps:** update npm non-major ([#444](https://github.com/fjcloudaiconsulting/ziftbook/issues/444)) ([e163fa1](https://github.com/fjcloudaiconsulting/ziftbook/commit/e163fa101b90c203414e4cc863e888a0a63d0dbf))

## [0.43.2](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.43.1...v0.43.2) (2026-11-18)


### Bug Fixes

* **deps:** update python non-major ([#445](https://github.com/fjcloudaiconsulting/ziftbook/issues/445)) ([2af5ce4](https://github.com/fjcloudaiconsulting/ziftbook/commit/2af5ce4f47884bff143ad774de9c45942e5e61e3))

## [0.43.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.43.0...v0.43.1) (2026-11-17)


### Bug Fixes

* **deps:** update dependency fastapi to v0.162.4 ([#439](https://github.com/fjcloudaiconsulting/ziftbook/issues/439)) ([7868ca9](https://github.com/fjcloudaiconsulting/ziftbook/commit/7868ca9d4ac9ce413bd10e9a3a80916d0df9c957))
* **deps:** update opentelemetry ([#441](https://github.com/fjcloudaiconsulting/ziftbook/issues/441)) ([e028ef6](https://github.com/fjcloudaiconsulting/ziftbook/commit/e028ef643644b90bb79b8a8ee04f2de15165084b))

## [0.43.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.42.1...v0.43.0) (2026-11-15)


### Features

* **backend:** each service says how clients pay: in person, their choice, a deposit or prepaid (ZIF-62) ([#436](https://github.com/fjcloudaiconsulting/ziftbook/issues/436)) ([a528ce9](https://github.com/fjcloudaiconsulting/ziftbook/commit/a528ce971f356019f6c97fe41462a44185ada0d8))
* **frontend:** owners choose how clients pay per service, and checkout takes a deposit or the full price up front (ZIF-62) ([#437](https://github.com/fjcloudaiconsulting/ziftbook/issues/437)) ([3106637](https://github.com/fjcloudaiconsulting/ziftbook/commit/3106637b288b9f3112ef9fad896be2d9bdd0ba19))


### Bug Fixes

* **backend:** a merchant consent that carries a member's address now fails instead of being cleared (ZIF-290) ([#434](https://github.com/fjcloudaiconsulting/ziftbook/issues/434)) ([5bde75d](https://github.com/fjcloudaiconsulting/ziftbook/commit/5bde75d0d878744bf50a4c8b35526e5f752f0c11))

## [0.42.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.42.0...v0.42.1) (2026-11-15)


### Bug Fixes

* **deps:** update npm non-major ([#427](https://github.com/fjcloudaiconsulting/ziftbook/issues/427)) ([d09626d](https://github.com/fjcloudaiconsulting/ziftbook/commit/d09626dbe2103e521bbfd352f373f6e628c13f75))
* **deps:** update python non-major ([#426](https://github.com/fjcloudaiconsulting/ziftbook/issues/426)) ([0279574](https://github.com/fjcloudaiconsulting/ziftbook/commit/0279574377f2ea4b9c81771e4f886bd9701ecb6c))

## [0.42.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.41.0...v0.42.0) (2026-11-11)


### Features

* **frontend:** admins suspend and reactivate a business from its page, and suspended members are told why at sign-in (ZIF-73) ([#432](https://github.com/fjcloudaiconsulting/ziftbook/issues/432)) ([897e151](https://github.com/fjcloudaiconsulting/ziftbook/commit/897e151d18a02437252b93350633d7599edf2278))

## [0.41.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.40.0...v0.41.0) (2026-11-11)


### Features

* **backend:** a suspended business is offline and its members can't sign in (ZIF-73) ([#428](https://github.com/fjcloudaiconsulting/ziftbook/issues/428)) ([de385c4](https://github.com/fjcloudaiconsulting/ziftbook/commit/de385c4edd29057ddf41f35b2bdcfdef608a3b58))
* **backend:** admins suspend and reactivate a business with a reason, and its owners are told (ZIF-73) ([#430](https://github.com/fjcloudaiconsulting/ziftbook/issues/430)) ([35788e2](https://github.com/fjcloudaiconsulting/ziftbook/commit/35788e296b712a34c1cd8528317f358da2b8c83e))


### Bug Fixes

* **backend:** the suspension email names the existing support address (ZIF-73) ([#431](https://github.com/fjcloudaiconsulting/ziftbook/issues/431)) ([6373ba8](https://github.com/fjcloudaiconsulting/ziftbook/commit/6373ba87d9ae9334639c4f9220901b3c390922c2))

## [0.40.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.39.0...v0.40.0) (2026-11-08)


### Features

* admins find and inspect businesses, read-only (ZIF-73) ([#422](https://github.com/fjcloudaiconsulting/ziftbook/issues/422)) ([fbef570](https://github.com/fjcloudaiconsulting/ziftbook/commit/fbef57006b6a7edea09a8a295cfcb6d5cda29b67))
* **web:** the Today page shows the gap after each booking, as the calendar does (ZIF-288) ([#419](https://github.com/fjcloudaiconsulting/ziftbook/issues/419)) ([12b7632](https://github.com/fjcloudaiconsulting/ziftbook/commit/12b76326b3b7dc457457a3bc427ac5ef15bcfb62))


### Bug Fixes

* **backend:** a merchant-entered consent stores no staff address, and a consent's address is cleared a year after the answer changes (ZIF-156) ([#421](https://github.com/fjcloudaiconsulting/ziftbook/issues/421)) ([36cfe84](https://github.com/fjcloudaiconsulting/ziftbook/commit/36cfe849b9068db35f5706531937d2cfe2d9705d))
* **web:** every tab bar fades at its edges, and the selected Settings tab scrolls into view however it was chosen (ZIF-289) ([#420](https://github.com/fjcloudaiconsulting/ziftbook/issues/420)) ([998b8bc](https://github.com/fjcloudaiconsulting/ziftbook/commit/998b8bc919685a9be91ff73c1efdf1963bf8bd05))

## [0.39.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.38.0...v0.39.0) (2026-11-08)


### Features

* **web:** Settings groups its sections into tabs (ZIF-161) ([#414](https://github.com/fjcloudaiconsulting/ziftbook/issues/414)) ([36c3bb6](https://github.com/fjcloudaiconsulting/ziftbook/commit/36c3bb6f1e5750ddb492dd224c1223fe1faa93d5))
* **web:** the calendar colours bookings by status and draws each service's interval after it (ZIF-174) ([#415](https://github.com/fjcloudaiconsulting/ziftbook/issues/415)) ([d437733](https://github.com/fjcloudaiconsulting/ziftbook/commit/d4377339256bb04690f66b8e0349b2e02221e5e2))


### Bug Fixes

* an admin whose second-factor setup is locked is told so, instead of a new QR code (ZIF-275) ([#412](https://github.com/fjcloudaiconsulting/ziftbook/issues/412)) ([8fe7670](https://github.com/fjcloudaiconsulting/ziftbook/commit/8fe76706055fe694ac65c5c0dbd6d9e9c3f803f3))
* **backend:** a deploy's migration retries once when autovacuum deadlocks it (ZIF-287) ([#417](https://github.com/fjcloudaiconsulting/ziftbook/issues/417)) ([cb09756](https://github.com/fjcloudaiconsulting/ziftbook/commit/cb097561e7e1f3aa42edf25fa8a099ff0bdf21aa))
* **backend:** photos from phones that save HDR JPEGs (MPO) are accepted, decoding only the main image (ZIF-246) ([#409](https://github.com/fjcloudaiconsulting/ziftbook/issues/409)) ([8e990f2](https://github.com/fjcloudaiconsulting/ziftbook/commit/8e990f246e0588f3b802441a117593e82c68bd8e))
* **backend:** the health probe answers within 5 s when the database hangs (ZIF-160) ([#410](https://github.com/fjcloudaiconsulting/ziftbook/issues/410)) ([55aea54](https://github.com/fjcloudaiconsulting/ziftbook/commit/55aea542717533818edaaced4eaced370a7a49e4))
* consent evidence stores the wording, in the language, the confirming person saw (ZIF-108, ZIF-159) ([#416](https://github.com/fjcloudaiconsulting/ziftbook/issues/416)) ([3a32379](https://github.com/fjcloudaiconsulting/ziftbook/commit/3a32379bae4e1dd810eda92aec75e56f6476007d))

## [0.38.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.37.0...v0.38.0) (2026-11-07)


### Features

* **backend:** decode service photos in a sandboxed child process (ZIF-230) ([#375](https://github.com/fjcloudaiconsulting/ziftbook/issues/375)) ([407607b](https://github.com/fjcloudaiconsulting/ziftbook/commit/407607b3dbdf08377fefd3313927fed0c3ef1513))
* **backend:** emails carry an HTML part, with warmer copy and a booking card (ZIF-175) ([#406](https://github.com/fjcloudaiconsulting/ziftbook/issues/406)) ([0c66ba0](https://github.com/fjcloudaiconsulting/ziftbook/commit/0c66ba09c2a5ebaecb77b8e751d38463a7145f3a))

## [0.37.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.36.0...v0.37.0) (2026-11-07)


### Features

* a person's own language, the business currency in Settings, and the booking currency check (ZIF-102) ([#365](https://github.com/fjcloudaiconsulting/ziftbook/issues/365)) ([8d1d71d](https://github.com/fjcloudaiconsulting/ziftbook/commit/8d1d71d5e23b3874562f913c2a81da10f720068b))
* **web:** the console shows an erased client as "Erased client" (ZIF-58) ([#378](https://github.com/fjcloudaiconsulting/ziftbook/issues/378)) ([be804d3](https://github.com/fjcloudaiconsulting/ziftbook/commit/be804d35229e6a30e61d2d0ccbbc73a6f0bcc673))

## [0.36.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.35.0...v0.36.0) (2026-11-07)


### Features

* **backend:** a client creates a ziftbook account with no business (ZIF-146) ([#359](https://github.com/fjcloudaiconsulting/ziftbook/issues/359)) ([1f2a294](https://github.com/fjcloudaiconsulting/ziftbook/commit/1f2a294ae723bf47d390fed08e0f3fe87c2177af))
* **web:** on a phone, the calendar shows the time grid or the list (ZIF-283) ([#400](https://github.com/fjcloudaiconsulting/ziftbook/issues/400)) ([90154e1](https://github.com/fjcloudaiconsulting/ziftbook/commit/90154e1c06df2b150c5c725eaab4b0f467d89381))


### Bug Fixes

* **deps:** update npm non-major ([#373](https://github.com/fjcloudaiconsulting/ziftbook/issues/373)) ([a841039](https://github.com/fjcloudaiconsulting/ziftbook/commit/a841039a891b7ad7a46c18e5d97b8823df262568))
* **deps:** update python non-major ([#376](https://github.com/fjcloudaiconsulting/ziftbook/issues/376)) ([a813900](https://github.com/fjcloudaiconsulting/ziftbook/commit/a81390015507ebc9d42033ff984517484907ef50))

## [0.35.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.34.0...v0.35.0) (2026-11-07)


### Features

* owners are sent a confirmation link when they set or resend a contact email (ZIF-232) ([#393](https://github.com/fjcloudaiconsulting/ziftbook/issues/393)) ([286a2f0](https://github.com/fjcloudaiconsulting/ziftbook/commit/286a2f0c3d951821264ab1dedf97e908f80a5e84))

## [0.34.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.33.0...v0.34.0) (2026-11-07)


### Features

* the worker purges old sign-in failures, rate limits, sessions and stored addresses (ZIF-235) ([#369](https://github.com/fjcloudaiconsulting/ziftbook/issues/369)) ([6733176](https://github.com/fjcloudaiconsulting/ziftbook/commit/6733176b84371b09848d9dcc6c459dfaa22ec735))
* **web:** the privacy notice states how long each kind of data is kept (ZIF-263) ([#380](https://github.com/fjcloudaiconsulting/ziftbook/issues/380)) ([d591aa1](https://github.com/fjcloudaiconsulting/ziftbook/commit/d591aa16e7ff68fa76ea476f4337fbc09c759148))

## [0.33.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.32.0...v0.33.0) (2026-11-07)


### Features

* **backend:** a booking made while signed in links the client record and records who placed it (ZIF-146) ([#356](https://github.com/fjcloudaiconsulting/ziftbook/issues/356)) ([ec5a306](https://github.com/fjcloudaiconsulting/ziftbook/commit/ec5a3061531c3a0642242ba8568ec47007a7a854))
* **backend:** a person sets their own language (ZIF-102) ([#350](https://github.com/fjcloudaiconsulting/ziftbook/issues/350)) ([1478268](https://github.com/fjcloudaiconsulting/ziftbook/commit/14782684ef8187894d7f5962b04ed959344d92e3))
* **backend:** a person signs in to their ziftbook account, with or without a business (ZIF-146) ([#355](https://github.com/fjcloudaiconsulting/ziftbook/issues/355)) ([8cf7c2c](https://github.com/fjcloudaiconsulting/ziftbook/commit/8cf7c2c5a8003ecf18e3382fb295081e951a4f1d))
* **backend:** a signed-in person sees every booking their account placed (ZIF-146) ([#357](https://github.com/fjcloudaiconsulting/ziftbook/issues/357)) ([1dfb85d](https://github.com/fjcloudaiconsulting/ziftbook/commit/1dfb85d69848ce52db28f1d5a55493cf7feb0f7b))
* **backend:** an erased client still hears about cancellations and refunds (ZIF-58) ([#384](https://github.com/fjcloudaiconsulting/ziftbook/issues/384)) ([db6df3b](https://github.com/fjcloudaiconsulting/ziftbook/commit/db6df3b8e30af7f48a8417e88e08cd4c99ffbaba))
* **backend:** email prices use the currency's minor units and plain symbol (ZIF-102) ([#352](https://github.com/fjcloudaiconsulting/ziftbook/issues/352)) ([f7034c0](https://github.com/fjcloudaiconsulting/ziftbook/commit/f7034c0a700ad6ebbe2f4e5715439518db544e1c))
* **backend:** erasures are recorded outside the database, and a restore re-applies them (ZIF-58) ([#388](https://github.com/fjcloudaiconsulting/ziftbook/issues/388)) ([b1f4458](https://github.com/fjcloudaiconsulting/ziftbook/commit/b1f445820fa8c16b1c3aae5fab800ecd2da82605))
* **backend:** the console handles an erased client (ZIF-58) ([#371](https://github.com/fjcloudaiconsulting/ziftbook/issues/371)) ([57b7963](https://github.com/fjcloudaiconsulting/ziftbook/commit/57b796378f8dcc857b5e7513a8e040090655d873))
* **backend:** the owner changes the business's currency until its first booking (ZIF-102) ([#354](https://github.com/fjcloudaiconsulting/ziftbook/issues/354)) ([5eff0ee](https://github.com/fjcloudaiconsulting/ziftbook/commit/5eff0eeb15d877706890c2885f6048badfeef528))
* **backend:** the worker can send account sign-up links (ZIF-146) ([#358](https://github.com/fjcloudaiconsulting/ziftbook/issues/358)) ([490b198](https://github.com/fjcloudaiconsulting/ziftbook/commit/490b198323bd5814d49e1f6cf9e2ae5153c6695a))
* **db:** an erased client is a final tombstone (ZIF-58) ([#370](https://github.com/fjcloudaiconsulting/ziftbook/issues/370)) ([420f2f6](https://github.com/fjcloudaiconsulting/ziftbook/commit/420f2f6dce8ea6af96f2426a29e7e51d98163417))
* **db:** the erase core blanks a client of this business only (ZIF-58) ([#372](https://github.com/fjcloudaiconsulting/ziftbook/issues/372)) ([214b31d](https://github.com/fjcloudaiconsulting/ziftbook/commit/214b31d8046c19581cf1124f57a5d29ec3feb851))
* the worker mails and the API confirms a contact email link (ZIF-232) ([#391](https://github.com/fjcloudaiconsulting/ziftbook/issues/391)) ([29f8092](https://github.com/fjcloudaiconsulting/ziftbook/commit/29f809234f3b9ec8f6d208e99b80a56cecc0bb35))
* **web:** a page confirms a contact email from its link (ZIF-232) ([#392](https://github.com/fjcloudaiconsulting/ziftbook/issues/392)) ([2af9aa7](https://github.com/fjcloudaiconsulting/ziftbook/commit/2af9aa7b6d4c42d1d8cf7487ccea446512f94fa7))
* **web:** prices use the currency's minor units and plain symbol (ZIF-102) ([#353](https://github.com/fjcloudaiconsulting/ziftbook/issues/353)) ([8682daf](https://github.com/fjcloudaiconsulting/ziftbook/commit/8682daf5f4fd51cf05c7537a75bdbbe3dda92c9e))


### Bug Fixes

* a contact email is used only once its inbox confirmed it (ZIF-232) ([#389](https://github.com/fjcloudaiconsulting/ziftbook/issues/389)) ([ebd6ce4](https://github.com/fjcloudaiconsulting/ziftbook/commit/ebd6ce4305e2dea5d2b1f23d4d16b9cda03f3545))
* **backend:** an invite is written in the invitee's own language when they have one (ZIF-102) ([#351](https://github.com/fjcloudaiconsulting/ziftbook/issues/351)) ([45884cb](https://github.com/fjcloudaiconsulting/ziftbook/commit/45884cbd7e7574439999bf75b84288662c32bf7f))
* **backend:** bound concurrent limiter calls per address (ZIF-264) ([#381](https://github.com/fjcloudaiconsulting/ziftbook/issues/381)) ([c235175](https://github.com/fjcloudaiconsulting/ziftbook/commit/c2351755758c018832d67452e7f40a79b5617858))
* contact emails saved before confirmation existed wait for it (ZIF-232) ([#390](https://github.com/fjcloudaiconsulting/ziftbook/issues/390)) ([c09177e](https://github.com/fjcloudaiconsulting/ziftbook/commit/c09177eb7a9a84ceacacb6914544776703c37c41))
* **db:** admin second-factor failures leak over time instead of resetting on a pass (ZIF-234) ([#366](https://github.com/fjcloudaiconsulting/ziftbook/issues/366)) ([b2df12c](https://github.com/fjcloudaiconsulting/ziftbook/commit/b2df12cad5316067efcb73afcc440d9f47a9630b))
* **db:** an admin's TOTP attempt counts in its own transaction before its code is checked (ZIF-261) ([#385](https://github.com/fjcloudaiconsulting/ziftbook/issues/385)) ([db1418e](https://github.com/fjcloudaiconsulting/ziftbook/commit/db1418e43fbddf3e5a5459d0a8df3f17ca7af766))
* **db:** beginning an admin's TOTP enrolment again keeps its wrong-code count (ZIF-262) ([#386](https://github.com/fjcloudaiconsulting/ziftbook/issues/386)) ([878c651](https://github.com/fjcloudaiconsulting/ziftbook/commit/878c651b1e15d9b824199c294aa6e2fdb3519a33))

## [0.32.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.31.1...v0.32.0) (2026-11-01)


### Features

* the API accepts CSP violation reports and pages send them there (ZIF-236) ([#368](https://github.com/fjcloudaiconsulting/ziftbook/issues/368)) ([ffe63eb](https://github.com/fjcloudaiconsulting/ziftbook/commit/ffe63ebf0e15dfe5428e7c77bf6d6540e8ab2aef))


### Bug Fixes

* **db:** contract steps of the database privilege hardening (ZB-08, ZB-10, ZB-15) ([#336](https://github.com/fjcloudaiconsulting/ziftbook/issues/336)) ([b249823](https://github.com/fjcloudaiconsulting/ziftbook/commit/b249823e04fdb325935dde6821aa54978e5a5a29))

## [0.31.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.31.0...v0.31.1) (2026-11-01)


### Bug Fixes

* **deps:** update dependency fastapi to v0.162.0 ([#328](https://github.com/fjcloudaiconsulting/ziftbook/issues/328)) ([ca47fc4](https://github.com/fjcloudaiconsulting/ziftbook/commit/ca47fc4cc98007ef3c2f17fcfc5e53c6fc4539c9))
* **deps:** update npm non-major ([#345](https://github.com/fjcloudaiconsulting/ziftbook/issues/345)) ([a1592e6](https://github.com/fjcloudaiconsulting/ziftbook/commit/a1592e64456059fc9e46dc8acfb2e0b441b3897d))
* **deps:** update python non-major ([#361](https://github.com/fjcloudaiconsulting/ziftbook/issues/361)) ([9a7b566](https://github.com/fjcloudaiconsulting/ziftbook/commit/9a7b5661caeb887f4153fa99f63d465136f6d623))

## [0.31.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.30.0...v0.31.0) (2026-10-24)


### Features

* **backend:** removing a member ends the membership and keeps their bookings (ZIF-112) ([#322](https://github.com/fjcloudaiconsulting/ziftbook/issues/322)) ([b90ef0f](https://github.com/fjcloudaiconsulting/ziftbook/commit/b90ef0f16acee22b423b0a5c0dca030533c4bfca))
* **backend:** token-free client emails reply to the business's contact email (ZIF-99) ([#324](https://github.com/fjcloudaiconsulting/ziftbook/issues/324)) ([1c6d45e](https://github.com/fjcloudaiconsulting/ziftbook/commit/1c6d45eb38597ea63ebf4f375d10fe08746f9ff8))


### Bug Fixes

* authentication and abuse-limit hardening (ZB-20, ZB-04, ZB-01, ZB-17, ZB-18, ZB-19, ZB-05, ZB-25) ([#333](https://github.com/fjcloudaiconsulting/ziftbook/issues/333)) ([c376409](https://github.com/fjcloudaiconsulting/ziftbook/commit/c37640960be93e96c23e25dd84d1910c98885a9f))
* **backend:** reject non-ASCII contact emails before writing the header (Python 3.15) ([#326](https://github.com/fjcloudaiconsulting/ziftbook/issues/326)) ([c673517](https://github.com/fjcloudaiconsulting/ziftbook/commit/c6735174c44e54c391e457a65fdb1d37cabd2d7b))
* **backend:** the API and the worker log which database role they run as (ZB-08) ([#342](https://github.com/fjcloudaiconsulting/ziftbook/issues/342)) ([d80bda5](https://github.com/fjcloudaiconsulting/ziftbook/commit/d80bda503dd8f56abe5c05904e6c1be440411fb3))
* **backend:** wrong admin passwords on the business sign-in count toward the admin limit (ZB-18) ([#343](https://github.com/fjcloudaiconsulting/ziftbook/issues/343)) ([5cf3031](https://github.com/fjcloudaiconsulting/ziftbook/commit/5cf3031064b4f47442ee8e3a2551d6958e5a2c21))
* booking and client-data hardening (ZB-02, ZB-03, ZB-13, ZB-27, ZB-14, ZB-16) ([#331](https://github.com/fjcloudaiconsulting/ziftbook/issues/331)) ([7b883ec](https://github.com/fjcloudaiconsulting/ziftbook/commit/7b883ecf26b199ae44297522d82450513ae89b72))
* **db:** bootstrap.sql stops when the temporary-table revoke did not take (ZB-31) ([#341](https://github.com/fjcloudaiconsulting/ziftbook/issues/341)) ([a2e1dd9](https://github.com/fjcloudaiconsulting/ziftbook/commit/a2e1dd9bd72ae71c481e982b3829f8bd38cc201c))
* declining a paid booking request is the owner's (ZB-02) ([#344](https://github.com/fjcloudaiconsulting/ziftbook/issues/344)) ([34a6cec](https://github.com/fjcloudaiconsulting/ziftbook/commit/34a6ceca184ac89842478a5dd85ea4462cbce679))
* **deps:** patch Pillow, Next.js, certifi and mako, and add a Renovate release-age cooldown (ZB-33, ZB-34, ZB-35, ZB-36, ZB-06) ([#329](https://github.com/fjcloudaiconsulting/ziftbook/issues/329)) ([e9297b0](https://github.com/fjcloudaiconsulting/ziftbook/commit/e9297b0c371d53892c34cfd92de195e4e1d7538c))
* **deps:** update dependency fastapi to v0.161.1 ([#270](https://github.com/fjcloudaiconsulting/ziftbook/issues/270)) ([6695e24](https://github.com/fjcloudaiconsulting/ziftbook/commit/6695e24bd25bc068949c56a77bf8363e6e848385))
* **deps:** update frontend OpenTelemetry to v3 and move to sdk-trace ([#327](https://github.com/fjcloudaiconsulting/ziftbook/issues/327)) ([e049225](https://github.com/fjcloudaiconsulting/ziftbook/commit/e0492255623bdfa314f0fc61b4f3ca49d78c27fd))
* **deps:** update npm non-major ([#274](https://github.com/fjcloudaiconsulting/ziftbook/issues/274)) ([4c75e81](https://github.com/fjcloudaiconsulting/ziftbook/commit/4c75e8149543cf97f88438d85209e8a0ed5892dc))
* **deps:** update opentelemetry ([#313](https://github.com/fjcloudaiconsulting/ziftbook/issues/313)) ([0942e15](https://github.com/fjcloudaiconsulting/ziftbook/commit/0942e159dea087ae8a81a1c49de8a17d68d1f18c))
* **deps:** update python non-major ([#315](https://github.com/fjcloudaiconsulting/ziftbook/issues/315)) ([a45bfa5](https://github.com/fjcloudaiconsulting/ziftbook/commit/a45bfa530560b58ac445ad40cb4bf7597c365dfb))
* supply-chain and configuration hardening (ZB-07, ZB-22, ZB-23, ZB-24, ZB-26) ([#332](https://github.com/fjcloudaiconsulting/ziftbook/issues/332)) ([1db3f2b](https://github.com/fjcloudaiconsulting/ziftbook/commit/1db3f2bd1ccde3217663a198da497d74bba93c2b))
* **web:** security headers, request ids and a nonce-based CSP (ZB-28, ZB-29, ZB-30, ZB-12) ([#335](https://github.com/fjcloudaiconsulting/ziftbook/issues/335)) ([4b29f61](https://github.com/fjcloudaiconsulting/ziftbook/commit/4b29f61cb00892225d446f95fe60e6ee8aa93e35))

## [0.30.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.29.0...v0.30.0) (2026-10-22)


### Features

* **frontend:** settings use the desktop width, a section's name and purpose beside its fields (ZIF-163) ([#319](https://github.com/fjcloudaiconsulting/ziftbook/issues/319)) ([5fc89f3](https://github.com/fjcloudaiconsulting/ziftbook/commit/5fc89f30eb5e9e6792d183eccea6d9fccd2ca6fc))

## [0.29.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.28.0...v0.29.0) (2026-10-22)


### Features

* **frontend:** the dev version line reads v0.28.0-dev, so dev never looks like a stable release (ZIF-158) ([#318](https://github.com/fjcloudaiconsulting/ziftbook/issues/318)) ([499438d](https://github.com/fjcloudaiconsulting/ziftbook/commit/499438d15794a48b5d947b279af60fa5e7cae2e5))


### Bug Fixes

* **deps:** update python non-major ([#269](https://github.com/fjcloudaiconsulting/ziftbook/issues/269)) ([1aa103b](https://github.com/fjcloudaiconsulting/ziftbook/commit/1aa103bba02c2d6fb1ec24f7790a59edd0ff06ca))
* **frontend:** the card check loads its payment fields again on Stripe.js 10 (ZIF-158) ([#317](https://github.com/fjcloudaiconsulting/ziftbook/issues/317)) ([f364d89](https://github.com/fjcloudaiconsulting/ziftbook/commit/f364d89f36b88a44d48a951f1f5dfeac3fd96ad3))
* the API gets ZIF_APP_URL too, so Stripe's onboarding returns to the web app (ZIF-158) ([#316](https://github.com/fjcloudaiconsulting/ziftbook/issues/316)) ([6e15218](https://github.com/fjcloudaiconsulting/ziftbook/commit/6e152188906fb571e2f28034509583fd12ed7191))

## [0.28.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.27.0...v0.28.0) (2026-10-21)


### Features

* **frontend:** show the app version on dev (ZIF-158) ([#312](https://github.com/fjcloudaiconsulting/ziftbook/issues/312)) ([b3a99d3](https://github.com/fjcloudaiconsulting/ziftbook/commit/b3a99d31dcb20138e43e344fb3d561d920a46834))


### Bug Fixes

* **backend:** create Stripe accounts on the preview API version (ZIF-158) ([#309](https://github.com/fjcloudaiconsulting/ziftbook/issues/309)) ([315a9c5](https://github.com/fjcloudaiconsulting/ziftbook/commit/315a9c59fe1dc64ea2eaeaca28bc65320f4d2730))

## [0.27.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.26.1...v0.27.0) (2026-10-21)


### Features

* **backend:** checkout checks the client's card (ZIF-158) ([#302](https://github.com/fjcloudaiconsulting/ziftbook/issues/302)) ([5b88860](https://github.com/fjcloudaiconsulting/ziftbook/commit/5b888601d2356878beb358fb6ab607b0242d6afe))
* **backend:** clients pay in advance, refunds follow the terms (ZIF-158) ([#304](https://github.com/fjcloudaiconsulting/ziftbook/issues/304)) ([3abf303](https://github.com/fjcloudaiconsulting/ziftbook/commit/3abf303661719e99990e285c26fbae470740c830))
* **backend:** every booking keeps the name, phone and message the client typed (ZIF-157) ([#292](https://github.com/fjcloudaiconsulting/ziftbook/issues/292)) ([e221ea4](https://github.com/fjcloudaiconsulting/ziftbook/commit/e221ea4e67b24063f5ba13443cf19bef8482e1e6))
* **backend:** guests book straight from the booking page, without an emailed link (ZIF-157) ([#293](https://github.com/fjcloudaiconsulting/ziftbook/issues/293)) ([2b98195](https://github.com/fjcloudaiconsulting/ziftbook/commit/2b9819579decc8034ff9bdcc1470567b07425035))
* **backend:** owners connect their business to Stripe (ZIF-158) ([#300](https://github.com/fjcloudaiconsulting/ziftbook/issues/300)) ([d201eef](https://github.com/fjcloudaiconsulting/ziftbook/commit/d201eefe259c513432b525aa41d7b2545caac866))
* clients move a booking request until it is confirmed (ZIF-157) ([#294](https://github.com/fjcloudaiconsulting/ziftbook/issues/294)) ([3d20809](https://github.com/fjcloudaiconsulting/ziftbook/commit/3d20809264f80c9dd171ac97fa56e361e6f59437))
* **frontend:** bookings show what was paid and refunded (ZIF-158) ([#306](https://github.com/fjcloudaiconsulting/ziftbook/issues/306)) ([d0815ee](https://github.com/fjcloudaiconsulting/ziftbook/commit/d0815ee274d0e1c7c38ba13e24bcd07ed4c85351))
* **frontend:** clients book from a service dialog and a checkout page (ZIF-157) ([#297](https://github.com/fjcloudaiconsulting/ziftbook/issues/297)) ([62bbf7d](https://github.com/fjcloudaiconsulting/ziftbook/commit/62bbf7d41a008b1e037a955d5890797ae7a0fa06))
* **frontend:** owners connect to Stripe from settings (ZIF-158) ([#303](https://github.com/fjcloudaiconsulting/ziftbook/issues/303)) ([679be82](https://github.com/fjcloudaiconsulting/ziftbook/commit/679be824778c078f915ffd0d7273db79803ddb15))
* **frontend:** the phone country picker shows flags and searches by country or code (ZIF-157) ([#298](https://github.com/fjcloudaiconsulting/ziftbook/issues/298)) ([0a14ce4](https://github.com/fjcloudaiconsulting/ziftbook/commit/0a14ce4c2118fbf35d4b1e6c885fd0f00ee199ce))


### Bug Fixes

* **backend:** a refund Stripe refuses is flagged for the business once, not retried every hour (ZIF-158) ([#307](https://github.com/fjcloudaiconsulting/ziftbook/issues/307)) ([0f72630](https://github.com/fjcloudaiconsulting/ziftbook/commit/0f726302d8c7ac84bf14df9b60adb68054712e4e))
* **backend:** the seed sends a phone with every guest booking again ([#295](https://github.com/fjcloudaiconsulting/ziftbook/issues/295)) ([1be5c1a](https://github.com/fjcloudaiconsulting/ziftbook/commit/1be5c1a67846fe88fe4a64279de04f0bf908ce8b))
* **frontend:** admins can sign out again on prod ([#289](https://github.com/fjcloudaiconsulting/ziftbook/issues/289)) ([abddc01](https://github.com/fjcloudaiconsulting/ziftbook/commit/abddc01902dfee6901d82215e1488d9710504f22))
* **frontend:** counts of one read right in every language ([#296](https://github.com/fjcloudaiconsulting/ziftbook/issues/296)) ([9dee7c9](https://github.com/fjcloudaiconsulting/ziftbook/commit/9dee7c935cf6bb5e325737ce74584b1594c2f7ed))

## [0.26.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.26.0...v0.26.1) (2026-10-18)


### Bug Fixes

* **backend:** the backend image starts again; the S3 type stubs are imported for type checking only (ZIF-133) ([#287](https://github.com/fjcloudaiconsulting/ziftbook/issues/287)) ([25681e4](https://github.com/fjcloudaiconsulting/ziftbook/commit/25681e47305bd106635fdfb1987d023f02e60697))

## [0.26.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.25.0...v0.26.0) (2026-10-18)


### Features

* **backend:** owners upload a service photo, checked and resized before it is linked (ZIF-133) ([#279](https://github.com/fjcloudaiconsulting/ziftbook/issues/279)) ([aed5670](https://github.com/fjcloudaiconsulting/ziftbook/commit/aed56701af8d664536e6274fa5e81dfe0ee9c6f7))
* **backend:** the worker prunes jobs finished more than 30 days ago (ZIF-35) ([#267](https://github.com/fjcloudaiconsulting/ziftbook/issues/267)) ([6c9ca48](https://github.com/fjcloudaiconsulting/ziftbook/commit/6c9ca482dee4226ab300489007f614ddeeba1268))
* every service shows a placeholder picture, picked from its name or by the owner (ZIF-133) ([#276](https://github.com/fjcloudaiconsulting/ziftbook/issues/276)) ([327b465](https://github.com/fjcloudaiconsulting/ziftbook/commit/327b465965040ce7512490f8036186a27477bfc7))
* **frontend:** a mistyped address shows a "page not found" in the visitor's language (ZIF-148) ([#273](https://github.com/fjcloudaiconsulting/ziftbook/issues/273)) ([9ea5558](https://github.com/fjcloudaiconsulting/ziftbook/commit/9ea55584165982ae099c6f5a5ab6d58528c08411))
* **frontend:** clients can read ziftbook's Terms and Privacy pages (ZIF-147) ([#275](https://github.com/fjcloudaiconsulting/ziftbook/issues/275)) ([c796d3c](https://github.com/fjcloudaiconsulting/ziftbook/commit/c796d3c2ef7f4fed30d42d40739a246e0a62e60e))
* **frontend:** owners add, replace and remove a service photo, and every list shows it (ZIF-133) ([#281](https://github.com/fjcloudaiconsulting/ziftbook/issues/281)) ([8a88674](https://github.com/fjcloudaiconsulting/ziftbook/commit/8a88674589a664a2c91ceb6f604a4ba196fcf971))
* **frontend:** the guest reschedule page uses the booking page's day and time picker (ZIF-149) ([#277](https://github.com/fjcloudaiconsulting/ziftbook/issues/277)) ([a452e7e](https://github.com/fjcloudaiconsulting/ziftbook/commit/a452e7ea1e8fb19ecd81f6019ad1a9fe00071394))
* online bookings need a phone, checked and stored in one international format (ZIF-152) ([#272](https://github.com/fjcloudaiconsulting/ziftbook/issues/272)) ([3f0ae29](https://github.com/fjcloudaiconsulting/ziftbook/commit/3f0ae29eb93787f819963c710c0504d967afc480))


### Bug Fixes

* **backend:** a failing healthcheck ping never stops the worker (ZIF-21) ([#271](https://github.com/fjcloudaiconsulting/ziftbook/issues/271)) ([53a5a12](https://github.com/fjcloudaiconsulting/ziftbook/commit/53a5a12d3e3b03de38c3c35c072c8a60d19c075b))
* **frontend:** keyboard focus scrolls clear of the console's sticky bars (ZIF-144) ([#278](https://github.com/fjcloudaiconsulting/ziftbook/issues/278)) ([46be628](https://github.com/fjcloudaiconsulting/ziftbook/commit/46be628696ac9ebd1460ae478bf7f685c6b7eaf9))
* **frontend:** the dev and build logs drop Edge-runtime and extension noise (ZIF-141) ([#268](https://github.com/fjcloudaiconsulting/ziftbook/issues/268)) ([f596766](https://github.com/fjcloudaiconsulting/ziftbook/commit/f5967660cf876d68e2753fd03d11975f5b735287))
* **frontend:** the privacy notice names server logs at Grafana Labs and service photos at Cloudflare (ZIF-89) ([#283](https://github.com/fjcloudaiconsulting/ziftbook/issues/283)) ([d5bb154](https://github.com/fjcloudaiconsulting/ziftbook/commit/d5bb15462684fb04fd49fb53435460e112d58c91))
* **frontend:** the Terms and Privacy pages name FJ Cloud & AI Consulting and its details (ZIF-147) ([#285](https://github.com/fjcloudaiconsulting/ziftbook/issues/285)) ([9ebc315](https://github.com/fjcloudaiconsulting/ziftbook/commit/9ebc315d9220621ea96c1a44cc30380ea0237936))

## [0.25.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.24.1...v0.25.0) (2026-10-15)


### Features

* **backend:** admins need a second factor (ZIF-71) ([#259](https://github.com/fjcloudaiconsulting/ziftbook/issues/259)) ([35e0d15](https://github.com/fjcloudaiconsulting/ziftbook/commit/35e0d150fa2b927e9a6cd83c4cbc537a348f8a3f))
* **backend:** first-run setup creates the platform admin with a deployment token (ZIF-70) ([#256](https://github.com/fjcloudaiconsulting/ziftbook/issues/256)) ([1053e39](https://github.com/fjcloudaiconsulting/ziftbook/commit/1053e39c3e6526b7e8a9071fd4c1aab6ccd34cb1))
* **backend:** platform admin role and grant/revoke CLI (ZIF-70) ([#253](https://github.com/fjcloudaiconsulting/ziftbook/issues/253)) ([b413b8b](https://github.com/fjcloudaiconsulting/ziftbook/commit/b413b8b4c6c05ba906175bcc06fdf5f6dfc9eaca))
* **backend:** platform admins sign in to their own short-lived session (ZIF-70) ([#255](https://github.com/fjcloudaiconsulting/ziftbook/issues/255)) ([d5a3af7](https://github.com/fjcloudaiconsulting/ziftbook/commit/d5a3af75ab9a1be6711a35b180c2cbed9f6b69d3))
* **backend:** reserve the setup slug for first-run setup (ZIF-70) ([#252](https://github.com/fjcloudaiconsulting/ziftbook/issues/252)) ([04a44a5](https://github.com/fjcloudaiconsulting/ziftbook/commit/04a44a5f16cdf71af0ebcaba5182e0bd20dcd0bc))
* **backend:** TOTP credentials and the enrol CLI (ZIF-71) ([#258](https://github.com/fjcloudaiconsulting/ziftbook/issues/258)) ([1656f9b](https://github.com/fjcloudaiconsulting/ziftbook/commit/1656f9b532080e6f61438fa05882475cf2c83473))
* **frontend:** the web app's API proxy and page errors as OTLP metrics (ZIF-88) ([#229](https://github.com/fjcloudaiconsulting/ziftbook/issues/229)) ([be17dbf](https://github.com/fjcloudaiconsulting/ziftbook/commit/be17dbfdf8e99ff14e72700575d73766a6e7aa0b))
* **web:** admin sign-in with two-factor (ZIF-71) ([#261](https://github.com/fjcloudaiconsulting/ziftbook/issues/261)) ([2999630](https://github.com/fjcloudaiconsulting/ziftbook/commit/29996302c1711f2addf873317a2d7f328e9f402d))
* **web:** first-run /setup page and redirect (ZIF-70) ([#262](https://github.com/fjcloudaiconsulting/ziftbook/issues/262)) ([1f59733](https://github.com/fjcloudaiconsulting/ziftbook/commit/1f597336b25ce668af442da85ab195ec8499faf1))


### Bug Fixes

* **deps:** update dependency fastapi to v0.143.1 ([#260](https://github.com/fjcloudaiconsulting/ziftbook/issues/260)) ([cc209a5](https://github.com/fjcloudaiconsulting/ziftbook/commit/cc209a58b45901a171eb698b6fd0f7b8c64a757b))
* **deps:** update dependency pydantic-settings to v2.16.0 ([#257](https://github.com/fjcloudaiconsulting/ziftbook/issues/257)) ([40e33c9](https://github.com/fjcloudaiconsulting/ziftbook/commit/40e33c90fb2a8eebd3130407c5ebea32ce6775cd))
* **migrations:** a migration that can't get a table lock fails in 5s instead of hanging the rollout (ZIF-34) ([#246](https://github.com/fjcloudaiconsulting/ziftbook/issues/246)) ([76c6cbc](https://github.com/fjcloudaiconsulting/ziftbook/commit/76c6cbcb44568d30664a9b64cb179759463843e3))

## [0.24.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.24.0...v0.24.1) (2026-10-12)


### Bug Fixes

* **deps:** update python non-major ([#232](https://github.com/fjcloudaiconsulting/ziftbook/issues/232)) ([3153e66](https://github.com/fjcloudaiconsulting/ziftbook/commit/3153e6649a5328aaddaef30df62fd00488a86678))

## [0.24.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.23.0...v0.24.0) (2026-10-10)


### Features

* **backend:** jobs, email, database pool and business metrics over OTLP (ZIF-88) ([#228](https://github.com/fjcloudaiconsulting/ziftbook/issues/228)) ([ce3e0f5](https://github.com/fjcloudaiconsulting/ziftbook/commit/ce3e0f56b566c42a2b5719503eac9f7169a9e522))


### Bug Fixes

* **backend:** a shift inside the hour DST skips is no longer relocated (ZIF-113) ([#221](https://github.com/fjcloudaiconsulting/ziftbook/issues/221)) ([227c5b0](https://github.com/fjcloudaiconsulting/ziftbook/commit/227c5b09b8a4298fe137b03f8be1207d1a47e0ac))
* **backend:** public bookings fail closed when no Turnstile secret is set (ZIF-116) ([#231](https://github.com/fjcloudaiconsulting/ziftbook/issues/231)) ([605db71](https://github.com/fjcloudaiconsulting/ziftbook/commit/605db7126a415e31433a6881b1bf59da24958a90))
* **deps:** update dependency fastapi to v0.143.0 ([#199](https://github.com/fjcloudaiconsulting/ziftbook/issues/199)) ([83a195f](https://github.com/fjcloudaiconsulting/ziftbook/commit/83a195fb721f789d724885c581b35ee0b615e651))
* **deps:** update npm non-major ([#202](https://github.com/fjcloudaiconsulting/ziftbook/issues/202)) ([0429ce4](https://github.com/fjcloudaiconsulting/ziftbook/commit/0429ce4959d28537e409f5d8400d84c938a04343))
* **deps:** update opentelemetry ([#203](https://github.com/fjcloudaiconsulting/ziftbook/issues/203)) ([c462380](https://github.com/fjcloudaiconsulting/ziftbook/commit/c46238094bfddf68b62d4e226523d0deefc95afb))
* **deps:** update python non-major ([#200](https://github.com/fjcloudaiconsulting/ziftbook/issues/200)) ([7ef0f7e](https://github.com/fjcloudaiconsulting/ziftbook/commit/7ef0f7e0beb16afe66a983c51efec7e1e7ca6f7d))
* **frontend:** an API request body over 64 KiB gets a 413 and never reaches the API truncated (ZIF-136) ([#222](https://github.com/fjcloudaiconsulting/ziftbook/issues/222)) ([a46d383](https://github.com/fjcloudaiconsulting/ziftbook/commit/a46d383ebd42e24b72ae8e541d09d79708af87c0))
* **frontend:** the Copy button shows Copied after copying the booking page address ([#224](https://github.com/fjcloudaiconsulting/ziftbook/issues/224)) ([6e888a6](https://github.com/fjcloudaiconsulting/ziftbook/commit/6e888a69af2c85aba25f05a85246133fbae02af9))

## [0.23.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.22.0...v0.23.0) (2026-10-08)


### Features

* **backend:** availability says which workers can take each slot (ZIF-100) ([#198](https://github.com/fjcloudaiconsulting/ziftbook/issues/198)) ([2dcadaf](https://github.com/fjcloudaiconsulting/ziftbook/commit/2dcadaf35ae34414ad09761287b67d24c0906c3f))
* **backend:** hold a guest's time until they confirm the emailed link (ZIF-117) ([#218](https://github.com/fjcloudaiconsulting/ziftbook/issues/218)) ([f3531fa](https://github.com/fjcloudaiconsulting/ziftbook/commit/f3531fa278f1e152f55c7aabb4d7d4971e56ad09))
* **backend:** make seed fills the local app with synthetic businesses, people and bookings (ZIF-142) ([#194](https://github.com/fjcloudaiconsulting/ziftbook/issues/194)) ([d1074d5](https://github.com/fjcloudaiconsulting/ziftbook/commit/d1074d54dd3ff6b1d5b854344752aff24ca4253a))
* **backend:** owners answer booking requests unless the business lets team members (ZIF-143) ([#208](https://github.com/fjcloudaiconsulting/ziftbook/issues/208)) ([2c7781b](https://github.com/fjcloudaiconsulting/ziftbook/commit/2c7781bf80da9c53d6db08378ec7ba9c17913e2d))
* **backend:** send mail through the Mailgun HTTP API, never SMTP (ZIF-151) ([#211](https://github.com/fjcloudaiconsulting/ziftbook/issues/211)) ([60d3249](https://github.com/fjcloudaiconsulting/ziftbook/commit/60d3249d4453138c67fdd72ab07b70d16210cad2))
* **frontend:** booking page clients pick a time and see who is free (ZIF-100) ([#206](https://github.com/fjcloudaiconsulting/ziftbook/issues/206)) ([e2d76ec](https://github.com/fjcloudaiconsulting/ziftbook/commit/e2d76ec21ee9f82d9d77f4ba61d1f57ad0404612))
* **frontend:** calendar shows 7 days from today, or Mon-Sun, and remembers the view (ZIF-143) ([#204](https://github.com/fjcloudaiconsulting/ziftbook/issues/204)) ([4d42428](https://github.com/fjcloudaiconsulting/ziftbook/commit/4d42428e764ee2f44bdaa26c74ebf906e5d99fc1))
* **frontend:** change a person's name and role from their page (ZIF-126) ([#214](https://github.com/fjcloudaiconsulting/ziftbook/issues/214)) ([6a511cf](https://github.com/fjcloudaiconsulting/ziftbook/commit/6a511cf405a388d35e8fb75a31a11aec08bd174e))
* **frontend:** edit a service's description and gap (ZIF-126) ([#215](https://github.com/fjcloudaiconsulting/ziftbook/issues/215)) ([b72313f](https://github.com/fjcloudaiconsulting/ziftbook/commit/b72313fdec875380d95b23417ebc70b9439b6a46))
* **frontend:** guests confirm the emailed link before their booking exists (ZIF-117) ([#220](https://github.com/fjcloudaiconsulting/ziftbook/issues/220)) ([c8fbf83](https://github.com/fjcloudaiconsulting/ziftbook/commit/c8fbf832682daa045818ce49ec76ef7e48b0a3e2))
* **frontend:** team members see their requests read only unless the business lets them answer (ZIF-143) ([#209](https://github.com/fjcloudaiconsulting/ziftbook/issues/209)) ([cf594bc](https://github.com/fjcloudaiconsulting/ziftbook/commit/cf594bc44c6335c5ac5c4ebec9be98cb1ec06f33))
* **frontend:** working hours start from the shop's opening hours in one click (ZIF-134) ([#207](https://github.com/fjcloudaiconsulting/ziftbook/issues/207)) ([8979e1f](https://github.com/fjcloudaiconsulting/ziftbook/commit/8979e1f18b4f1353e3bfdd8da61cb1e0c8d50e73))
* **services:** show when a service was archived (ZIF-126) ([#213](https://github.com/fjcloudaiconsulting/ziftbook/issues/213)) ([820b967](https://github.com/fjcloudaiconsulting/ziftbook/commit/820b967970fc4db7b83753b1e8941d61a339b300))
* **time-off:** blocking time over an appointment is refused and names it (ZIF-130) ([#212](https://github.com/fjcloudaiconsulting/ziftbook/issues/212)) ([c843f9e](https://github.com/fjcloudaiconsulting/ziftbook/commit/c843f9ed23aa9da24cdfea3f5de9fe3592190526))


### Bug Fixes

* **backend:** a stalled lock holder costs a booker a 503, not a hang for every tenant (ZIF-114) ([#217](https://github.com/fjcloudaiconsulting/ziftbook/issues/217)) ([29b370f](https://github.com/fjcloudaiconsulting/ziftbook/commit/29b370f58993e9c895966fbbf2f0856c60f96584))
* **backend:** auto-confirmed bookings count toward the per-address cap (ZIF-115) ([#216](https://github.com/fjcloudaiconsulting/ziftbook/issues/216)) ([712cfb9](https://github.com/fjcloudaiconsulting/ziftbook/commit/712cfb9809f6a7fda433311453f9fbfe3c96ccef))
* **backend:** cap request bodies at 64 KiB and refuse blank-looking names (ZIF-83) ([#196](https://github.com/fjcloudaiconsulting/ziftbook/issues/196)) ([622fb43](https://github.com/fjcloudaiconsulting/ziftbook/commit/622fb435e5e04c2347de19148521b69c18199b53))
* **deps:** update opentelemetry to v1.45.1 ([#192](https://github.com/fjcloudaiconsulting/ziftbook/issues/192)) ([23e8ef3](https://github.com/fjcloudaiconsulting/ziftbook/commit/23e8ef3654432a2258f0c503ef327da727095a4f))
* **frontend:** reopening a sign-up or reset link in an open tab starts the page over (ZIF-94) ([#195](https://github.com/fjcloudaiconsulting/ziftbook/issues/195)) ([d0a7cef](https://github.com/fjcloudaiconsulting/ziftbook/commit/d0a7cef7ab83d460fa8197d798485ddef746a271))
* **frontend:** week save bar names a refusal that is not about one day, and history comments go (ZIF-127) ([#197](https://github.com/fjcloudaiconsulting/ziftbook/issues/197)) ([4fc440e](https://github.com/fjcloudaiconsulting/ziftbook/commit/4fc440e1e1fb8e8f11bf2eded9477500e316226b))
* **landing:** www redirect moves to the zone rule, Worker runs only for / (INFRA-131) ([#188](https://github.com/fjcloudaiconsulting/ziftbook/issues/188)) ([d024cb4](https://github.com/fjcloudaiconsulting/ziftbook/commit/d024cb44f2abd28de464f9ad817ce9e064310a1f))

## [0.22.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.21.0...v0.22.0) (2026-10-06)


### Features

* **backend:** database health check and live smoke script (INFRA-120) ([#190](https://github.com/fjcloudaiconsulting/ziftbook/issues/190)) ([b1f5db3](https://github.com/fjcloudaiconsulting/ziftbook/commit/b1f5db3d7dac619d7012c42513f56cb025669de6))
* **web:** drop OTLP log export, logs are stdout JSON only (INFRA-118) ([#189](https://github.com/fjcloudaiconsulting/ziftbook/issues/189)) ([e161ee1](https://github.com/fjcloudaiconsulting/ziftbook/commit/e161ee1f335934d0926bb47ad519ddb1df093a23))

## [0.21.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.20.4...v0.21.0) (2026-10-04)


### Features

* **backend:** HTTP metrics on, logs leave on stdout only (INFRA-106) ([#183](https://github.com/fjcloudaiconsulting/ziftbook/issues/183)) ([93a49df](https://github.com/fjcloudaiconsulting/ziftbook/commit/93a49df55dffa3246620751c0a469060bd63545e))

## [0.20.4](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.20.3...v0.20.4) (2026-10-04)


### Bug Fixes

* **landing:** deploy with a Worker-scoped token from the landing environment (INFRA-113) ([#181](https://github.com/fjcloudaiconsulting/ziftbook/issues/181)) ([e507a66](https://github.com/fjcloudaiconsulting/ziftbook/commit/e507a66a3318b02a5bf2b511a5f1a4feb84e8402))

## [0.20.3](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.20.2...v0.20.3) (2026-10-03)


### Bug Fixes

* **ci:** release token carries the workflows permission (INFRA-78) ([#172](https://github.com/fjcloudaiconsulting/ziftbook/issues/172)) ([4e88489](https://github.com/fjcloudaiconsulting/ziftbook/commit/4e884894b9c3fd836c1e1b95c735b3846ccb6471))
* **deps:** update dependency fastapi to v0.142.2 ([#166](https://github.com/fjcloudaiconsulting/ziftbook/issues/166)) ([12547e1](https://github.com/fjcloudaiconsulting/ziftbook/commit/12547e1808203266983dcae7cdeec492ced8fa62))
* **deps:** update dependency next-intl to v4.14.9 ([#152](https://github.com/fjcloudaiconsulting/ziftbook/issues/152)) ([869dc9a](https://github.com/fjcloudaiconsulting/ziftbook/commit/869dc9ac23e9b7fbf8b122181c0570cf72d83ffb))
* **deps:** update dependency sqlalchemy to v2.1.3 ([#167](https://github.com/fjcloudaiconsulting/ziftbook/issues/167)) ([fce1740](https://github.com/fjcloudaiconsulting/ziftbook/commit/fce1740e1a1a3a7b713ed7931c223fda26b42af7))
* **deps:** update dependency tzdata to v2026.5 ([#174](https://github.com/fjcloudaiconsulting/ziftbook/issues/174)) ([7b85401](https://github.com/fjcloudaiconsulting/ziftbook/commit/7b85401b80db8faa1b8b520f70e05e182411714b))
* **deps:** update dependency uvicorn to v0.54.0 ([#168](https://github.com/fjcloudaiconsulting/ziftbook/issues/168)) ([13ecff4](https://github.com/fjcloudaiconsulting/ziftbook/commit/13ecff4070a77fe506b65b3fbcc5d24a9a72b32d))
* **deps:** update opentelemetry-python monorepo to v1.45.0 ([#169](https://github.com/fjcloudaiconsulting/ziftbook/issues/169)) ([04dcd6c](https://github.com/fjcloudaiconsulting/ziftbook/commit/04dcd6c4612a842c2d5adf13e6a19bb36fb63e8c))

## [0.20.2](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.20.1...v0.20.2) (2026-10-03)


### Bug Fixes

* **deps:** update nextjs monorepo to v16.3.8 ([#154](https://github.com/fjcloudaiconsulting/ziftbook/issues/154)) ([8b2e60e](https://github.com/fjcloudaiconsulting/ziftbook/commit/8b2e60ee3c4ce849c82637e66fe4f3999814d9a1))

## [0.20.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.20.0...v0.20.1) (2026-10-02)


### Bug Fixes

* **deps:** update dependency psycopg to v3.3.6 ([#153](https://github.com/fjcloudaiconsulting/ziftbook/issues/153)) ([06137a5](https://github.com/fjcloudaiconsulting/ziftbook/commit/06137a53902c36cd37b604340b70d12fe69ebfb7))

## [0.20.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.19.0...v0.20.0) (2026-10-01)


### Features

* **backend:** a declined client reads the business's message in their email (ZIF-121) ([#138](https://github.com/fjcloudaiconsulting/ziftbook/issues/138)) ([d6c8d73](https://github.com/fjcloudaiconsulting/ziftbook/commit/d6c8d735826b079cfd925dbb43b4033ae5a16a20))
* **backend:** the worker settles expired pending bookings on its own (ZIF-122) ([#136](https://github.com/fjcloudaiconsulting/ziftbook/issues/136)) ([b21c3b3](https://github.com/fjcloudaiconsulting/ziftbook/commit/b21c3b39e00134e7062c5a2e1d46dcbfcd468eed))
* everyone gives a name when they create an account (ZIF-131) ([#139](https://github.com/fjcloudaiconsulting/ziftbook/issues/139)) ([90117c6](https://github.com/fjcloudaiconsulting/ziftbook/commit/90117c6e5be32b9667fada839fc125601eb33037))
* **frontend:** owners change their business and booking settings in one place (ZIF-42) ([#140](https://github.com/fjcloudaiconsulting/ziftbook/issues/140)) ([0cb7b25](https://github.com/fjcloudaiconsulting/ziftbook/commit/0cb7b2516a5b33413eae53ca3857d0dd91f97d01))
* **frontend:** owners see their calendar and act on a booking from it (ZIF-57) ([#143](https://github.com/fjcloudaiconsulting/ziftbook/issues/143)) ([30f7b8b](https://github.com/fjcloudaiconsulting/ziftbook/commit/30f7b8b0730b01e5365c0b791b52c116e0f39372))
* **frontend:** owners set cancelling rules and team hours in Settings (ZIF-42) ([#141](https://github.com/fjcloudaiconsulting/ziftbook/issues/141)) ([ad2c78a](https://github.com/fjcloudaiconsulting/ziftbook/commit/ad2c78a5a8df3a76cb2c5273ff82859572805414))
* owners and team book walk-ins, move bookings and block time from the calendar (ZIF-57) ([#145](https://github.com/fjcloudaiconsulting/ziftbook/issues/145)) ([5d3ded7](https://github.com/fjcloudaiconsulting/ziftbook/commit/5d3ded718fab5b06de9f1007ec0dc13096077dc0))
* owners answer requests and see their day on Today (ZIF-57) ([#142](https://github.com/fjcloudaiconsulting/ziftbook/issues/142)) ([1786de6](https://github.com/fjcloudaiconsulting/ziftbook/commit/1786de689c09f16cf1271cf2a470727b0a0cc029))


### Bug Fixes

* **backend:** a client can move their booking into a slot a lapsed request was holding (ZIF-57) ([#144](https://github.com/fjcloudaiconsulting/ziftbook/issues/144)) ([7fe3fc4](https://github.com/fjcloudaiconsulting/ziftbook/commit/7fe3fc4a577535717235473ee7db5f45691437f2))
* **frontend:** land the calendar review fixes left out of [#143](https://github.com/fjcloudaiconsulting/ziftbook/issues/143) (ZIF-57) ([#146](https://github.com/fjcloudaiconsulting/ziftbook/issues/146)) ([710fe47](https://github.com/fjcloudaiconsulting/ziftbook/commit/710fe47dd3814b6c0e73415be8fdfb5f6bc54e67))

## [0.19.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.18.1...v0.19.0) (2026-09-29)


### Features

* **backend:** every business gets a slug and a public booking-page endpoint (ZIF-56) ([#131](https://github.com/fjcloudaiconsulting/ziftbook/issues/131)) ([e7ac572](https://github.com/fjcloudaiconsulting/ziftbook/commit/e7ac572d911a3e6d101a599ab5f21b8acd54e459))
* **frontend:** clients book online on each business's public page (ZIF-56) ([#134](https://github.com/fjcloudaiconsulting/ziftbook/issues/134)) ([86ae8c7](https://github.com/fjcloudaiconsulting/ziftbook/commit/86ae8c77befd9c8e876109adf1bdae4b91101a0d))
* owners publish their booking page when they are ready (ZIF-145) ([#135](https://github.com/fjcloudaiconsulting/ziftbook/issues/135)) ([f4deb7b](https://github.com/fjcloudaiconsulting/ziftbook/commit/f4deb7b9acac7d75d21415fec631dd61d31bacfe))


### Bug Fixes

* **frontend:** the save bar rests on the window edge at the end of a page (ZIF-124) ([#130](https://github.com/fjcloudaiconsulting/ziftbook/issues/130)) ([a1ae5e0](https://github.com/fjcloudaiconsulting/ziftbook/commit/a1ae5e05c76fdd6d6bb901702bb06183e9c0c7a3))

## [0.18.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.18.0...v0.18.1) (2026-09-28)


### Bug Fixes

* **frontend:** console buttons sit at their natural width on desktop ([#128](https://github.com/fjcloudaiconsulting/ziftbook/issues/128)) ([1fd483f](https://github.com/fjcloudaiconsulting/ziftbook/commit/1fd483f65e900f15de8cdd4b0bcf80030fce4969))

## [0.18.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.17.1...v0.18.0) (2026-09-28)


### Features

* **backend:** booking emails to clients and merchants, with a reminder and an .ics (ZIF-53) ([#124](https://github.com/fjcloudaiconsulting/ziftbook/issues/124)) ([0dcd03e](https://github.com/fjcloudaiconsulting/ziftbook/commit/0dcd03e0ec97142b7ac410cf04cef813860d7e2f))
* clients view, cancel or reschedule a booking from their email link (ZIF-54) ([#127](https://github.com/fjcloudaiconsulting/ziftbook/issues/127)) ([6164f8a](https://github.com/fjcloudaiconsulting/ziftbook/commit/6164f8a77ec00a21eb89701607df0eabbe3c7487))
* **dev:** export traces to the shared lgtm stack, document every observability switch (ZIF-90) ([#122](https://github.com/fjcloudaiconsulting/ziftbook/issues/122)) ([16ccd21](https://github.com/fjcloudaiconsulting/ziftbook/commit/16ccd211f0630a8b61586f5bf008a0244825fd18))
* **frontend:** the web server logs like the backend (ZIF-86) ([#119](https://github.com/fjcloudaiconsulting/ziftbook/issues/119)) ([238bc58](https://github.com/fjcloudaiconsulting/ziftbook/commit/238bc588ea545267ca657052e92c580c6641d087))
* logs go out over OTLP from the API, worker, migrations and web app (ZIF-137) ([#123](https://github.com/fjcloudaiconsulting/ziftbook/issues/123)) ([0b9a3eb](https://github.com/fjcloudaiconsulting/ziftbook/commit/0b9a3eb08fbcfd4fe34ffc1b4955d42a937f593b))
* traces from the web app through the API, database, jobs and email (ZIF-87) ([#121](https://github.com/fjcloudaiconsulting/ziftbook/issues/121)) ([1cc5aae](https://github.com/fjcloudaiconsulting/ziftbook/commit/1cc5aae574a0a1e1c2102d0246ea74b89e5fb952))

## [0.17.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.17.0...v0.17.1) (2026-09-23)


### Bug Fixes

* **config:** an empty environment variable falls back to its default ([#116](https://github.com/fjcloudaiconsulting/ziftbook/issues/116)) ([eb81dee](https://github.com/fjcloudaiconsulting/ziftbook/commit/eb81deee02544b785229c6c22da0942aa99b6a7f))
* **frontend:** service names and descriptions need no particular language (ZIF-50) ([#117](https://github.com/fjcloudaiconsulting/ziftbook/issues/117)) ([ff7920b](https://github.com/fjcloudaiconsulting/ziftbook/commit/ff7920bad92b387ff5e24d2f5cdebbd402a3b96e))

## [0.17.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.16.0...v0.17.0) (2026-09-23)


### Features

* **backend:** creating a service assigns its workers in the same request (ZIF-104) ([#106](https://github.com/fjcloudaiconsulting/ziftbook/issues/106)) ([aa66c5d](https://github.com/fjcloudaiconsulting/ziftbook/commit/aa66c5d9498119912dac96e7d45f8305f734968b))
* **backend:** time off can block whole days and runs of days (ZIF-101) ([#108](https://github.com/fjcloudaiconsulting/ziftbook/issues/108)) ([f65570c](https://github.com/fjcloudaiconsulting/ziftbook/commit/f65570c594bb54f721bd1bdabaf89e6cf120329d))
* **frontend:** owners and workers set working hours in the console (ZIF-50) ([#111](https://github.com/fjcloudaiconsulting/ziftbook/issues/111)) ([e2cffbd](https://github.com/fjcloudaiconsulting/ziftbook/commit/e2cffbdaa96e77a9f4b7979ed49b5947485d6249))
* **frontend:** owners create, edit and archive services in the console (ZIF-50) ([#112](https://github.com/fjcloudaiconsulting/ziftbook/issues/112)) ([c65917f](https://github.com/fjcloudaiconsulting/ziftbook/commit/c65917f3e9acc527808bb2e5aa0e56c148b2b2db))
* **frontend:** owners invite people to their business from the console (ZIF-50) ([#113](https://github.com/fjcloudaiconsulting/ziftbook/issues/113)) ([22e690c](https://github.com/fjcloudaiconsulting/ziftbook/commit/22e690ced82d3da2d011ec618f249f5d19ce0f8f))
* **frontend:** owners set the shop's opening hours in the console (ZIF-50) ([#110](https://github.com/fjcloudaiconsulting/ziftbook/issues/110)) ([ae5dd08](https://github.com/fjcloudaiconsulting/ziftbook/commit/ae5dd08779c3a63f3bb9027b1d678136ae79b13c))
* **frontend:** people block whole days or part of a day off in the console (ZIF-50) ([#114](https://github.com/fjcloudaiconsulting/ziftbook/issues/114)) ([9471b4a](https://github.com/fjcloudaiconsulting/ziftbook/commit/9471b4a091cc809fe537233091f4223328371c3f))
* **frontend:** the merchant console shell with navigation for owners and workers (ZIF-50) ([#107](https://github.com/fjcloudaiconsulting/ziftbook/issues/107)) ([183e478](https://github.com/fjcloudaiconsulting/ziftbook/commit/183e478de472e9ffb603c725adecb56f1d51aa93))

## [0.16.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.15.0...v0.16.0) (2026-09-22)


### Features

* **backend:** a business has opening hours that bound every worker and booking (ZIF-105) ([#100](https://github.com/fjcloudaiconsulting/ziftbook/issues/100)) ([93660ab](https://github.com/fjcloudaiconsulting/ziftbook/commit/93660ab8c2f491e5eb1a68d58aeaeffc052f7921))
* **backend:** configurable cancellation rules, snapshotted on each booking (ZIF-55) ([#105](https://github.com/fjcloudaiconsulting/ziftbook/issues/105)) ([576c498](https://github.com/fjcloudaiconsulting/ziftbook/commit/576c498dd4507ec9902424941194be8c2787eced))
* **backend:** merchants accept or decline pending bookings (ZIF-52) ([#104](https://github.com/fjcloudaiconsulting/ziftbook/issues/104)) ([11e0edf](https://github.com/fjcloudaiconsulting/ziftbook/commit/11e0edfba0e3f1e390bf80df0f6752bd67dd6239))


### Bug Fixes

* **backend:** run the test suite in parallel with one database per worker (ZIF-111) ([#103](https://github.com/fjcloudaiconsulting/ziftbook/issues/103)) ([01e4d1b](https://github.com/fjcloudaiconsulting/ziftbook/commit/01e4d1b9e1bcfd3c1d3774b3822a01998d12fc51))

## [0.15.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.14.0...v0.15.0) (2026-09-21)


### Features

* **backend:** clients and provable marketing consent per business (ZIF-49) ([#99](https://github.com/fjcloudaiconsulting/ziftbook/issues/99)) ([b13a3ed](https://github.com/fjcloudaiconsulting/ziftbook/commit/b13a3ed69df30a26f06da4ad77fb530f45067ae4))
* **backend:** members have a display name that clients see when booking (ZIF-97) ([#97](https://github.com/fjcloudaiconsulting/ziftbook/issues/97)) ([e2f27de](https://github.com/fjcloudaiconsulting/ziftbook/commit/e2f27defc110ec37bf616a7d7c963bc87c26778d))

## [0.14.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.13.0...v0.14.0) (2026-09-17)


### ⚠ BREAKING CHANGES

* web apps older than 0.12.0 can no longer complete a sign-up; they must send a country.

### Features

* **backend:** owners choose which workers perform each service (ZIF-45) ([#91](https://github.com/fjcloudaiconsulting/ziftbook/issues/91)) ([8a34709](https://github.com/fjcloudaiconsulting/ziftbook/commit/8a347097b2f259892c20c118e3248400e8465073))
* **backend:** public availability per service with automatic buffers (ZIF-48) ([#92](https://github.com/fjcloudaiconsulting/ziftbook/issues/92)) ([275b287](https://github.com/fjcloudaiconsulting/ziftbook/commit/275b287be92336154a0edd6eb41c838cbb18a3ac))
* require the business country at sign-up (ZIF-96) ([#90](https://github.com/fjcloudaiconsulting/ziftbook/issues/90)) ([904a5ed](https://github.com/fjcloudaiconsulting/ziftbook/commit/904a5eda382ec39d5d58e60f7ecfe2073c23170e))


### Bug Fixes

* failed jobs store the error class, never its message (ZIF-93) ([#89](https://github.com/fjcloudaiconsulting/ziftbook/issues/89)) ([3c4c8ee](https://github.com/fjcloudaiconsulting/ziftbook/commit/3c4c8ee08da679561a6c23dac5d1bcc91cf987a9))

## [0.13.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.12.0...v0.13.0) (2026-09-17)


### Features

* log job, email and startup events, and an opt-in SQL switch (ZIF-95) ([#87](https://github.com/fjcloudaiconsulting/ziftbook/issues/87)) ([2e1357e](https://github.com/fjcloudaiconsulting/ziftbook/commit/2e1357e8822984bfeeb006609edbdc941adb585c))


### Bug Fixes

* make up names the port that's taken and waits for Mailpit (ZIF-91) ([#86](https://github.com/fjcloudaiconsulting/ziftbook/issues/86)) ([8e0c2a5](https://github.com/fjcloudaiconsulting/ziftbook/commit/8e0c2a539fcb130c1bb5e7d14a498f28a5c7b695))

## [0.12.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.11.0...v0.12.0) (2026-09-17)


### Features

* **backend:** send, list, revoke and accept invites (ZIF-27) ([#82](https://github.com/fjcloudaiconsulting/ziftbook/issues/82)) ([ce5d652](https://github.com/fjcloudaiconsulting/ziftbook/commit/ce5d652e68ecd3ad7f0f2829dc2dbc55b9c65777))
* **frontend:** accept an invite to a business (ZIF-27) ([#83](https://github.com/fjcloudaiconsulting/ziftbook/issues/83)) ([c5bd2d1](https://github.com/fjcloudaiconsulting/ziftbook/commit/c5bd2d11e4fd8133527cfe3b34e956212deb1519))
* **frontend:** ask for the business's country at sign-up (ZIF-27) ([#80](https://github.com/fjcloudaiconsulting/ziftbook/issues/80)) ([51ce853](https://github.com/fjcloudaiconsulting/ziftbook/commit/51ce853e502248c970cc5f9c7bb51268feee9aca))
* structured, levelled logs for the API, worker and migrations (ZIF-85) ([#85](https://github.com/fjcloudaiconsulting/ziftbook/issues/85)) ([95f1797](https://github.com/fjcloudaiconsulting/ziftbook/commit/95f1797108e7469f1d6f7d688a8e4aa15daf0f5a))


### Bug Fixes

* rate limits and audit events see the visitor's address (ZIF-82) ([#84](https://github.com/fjcloudaiconsulting/ziftbook/issues/84)) ([ab91434](https://github.com/fjcloudaiconsulting/ziftbook/commit/ab914341ef6fbbff55209f2f4dc304d3f091da3c))

## [0.11.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.10.0...v0.11.0) (2026-09-17)


### Features

* **backend:** business country, currency and language at sign-up (ZIF-27) ([#70](https://github.com/fjcloudaiconsulting/ziftbook/issues/70)) ([7573b94](https://github.com/fjcloudaiconsulting/ziftbook/commit/7573b9473d78ab0640a6ef3d6306c8c4cc3a142e))
* **backend:** invites table and invite email (ZIF-27) ([#75](https://github.com/fjcloudaiconsulting/ziftbook/issues/75)) ([5f48fea](https://github.com/fjcloudaiconsulting/ziftbook/commit/5f48fea57c43e6f69476c7b6c92eca8f53cd7ef7))
* **backend:** list, promote, demote and remove members (ZIF-27) ([#72](https://github.com/fjcloudaiconsulting/ziftbook/issues/72)) ([2726fe2](https://github.com/fjcloudaiconsulting/ziftbook/commit/2726fe27ca5a71e664276b9aacb0efce70523c9f))
* **backend:** owners manage their business's services (ZIF-44) ([#71](https://github.com/fjcloudaiconsulting/ziftbook/issues/71)) ([08df698](https://github.com/fjcloudaiconsulting/ziftbook/commit/08df69897e0be0e81fb96cb7d915f89f2202e337))
* **backend:** working hours with split shifts (ZIF-46) ([#73](https://github.com/fjcloudaiconsulting/ziftbook/issues/73)) ([5459afe](https://github.com/fjcloudaiconsulting/ziftbook/commit/5459afe5a915cee9f7a5673f7cc91671b2f885a4))
* **backend:** workers block time off (ZIF-47) ([#76](https://github.com/fjcloudaiconsulting/ziftbook/issues/76), shipped inside [#77](https://github.com/fjcloudaiconsulting/ziftbook/issues/77)) ([6e00019](https://github.com/fjcloudaiconsulting/ziftbook/commit/6e00019df6bba91e2e56e6ba6c02feaa38e356db))


### Bug Fixes

* **backend:** merge the two migration heads (ZIF-27, ZIF-46) ([#77](https://github.com/fjcloudaiconsulting/ziftbook/issues/77)) ([6e00019](https://github.com/fjcloudaiconsulting/ziftbook/commit/6e00019df6bba91e2e56e6ba6c02feaa38e356db))

## [0.10.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.9.0...v0.10.0) (2026-09-16)


### Features

* **backend:** record settings changes in the audit log (ZIF-23) ([#68](https://github.com/fjcloudaiconsulting/ziftbook/issues/68)) ([d49b078](https://github.com/fjcloudaiconsulting/ziftbook/commit/d49b078534b9aac053d253c3d38f1b6bcef20018))

## [0.9.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.8.0...v0.9.0) (2026-09-16)


### Features

* **backend:** an append-only audit log table (ZIF-28) ([#63](https://github.com/fjcloudaiconsulting/ziftbook/issues/63)) ([e50b662](https://github.com/fjcloudaiconsulting/ziftbook/commit/e50b662d6d9f140283e46c74d4ec58e4719103d0))
* **backend:** business settings with typed defaults (ZIF-23) ([#66](https://github.com/fjcloudaiconsulting/ziftbook/issues/66)) ([dc302d2](https://github.com/fjcloudaiconsulting/ziftbook/commit/dc302d2dde06063bec749dc87347532b5b90bea9))
* **backend:** owners read their business's audit log (ZIF-28) ([#65](https://github.com/fjcloudaiconsulting/ziftbook/issues/65)) ([223bbf2](https://github.com/fjcloudaiconsulting/ziftbook/commit/223bbf23981225b2ed57f46e64d188e81645aebb))
* **backend:** record sign-ins, sign-outs, new businesses and resets in the audit log (ZIF-28) ([#64](https://github.com/fjcloudaiconsulting/ziftbook/issues/64)) ([2791319](https://github.com/fjcloudaiconsulting/ziftbook/commit/2791319b6410268e9ba807f608bf3b5014386878))

## [0.8.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.7.0...v0.8.0) (2026-09-15)


### Features

* **backend:** reset a forgotten password by email link (ZIF-25) ([#60](https://github.com/fjcloudaiconsulting/ziftbook/issues/60)) ([ad31972](https://github.com/fjcloudaiconsulting/ziftbook/commit/ad319726053101c59eb67c2c20092741e7488b2e))
* **backend:** sign in with email and password (ZIF-25) ([#58](https://github.com/fjcloudaiconsulting/ziftbook/issues/58)) ([46e9474](https://github.com/fjcloudaiconsulting/ziftbook/commit/46e9474a535d3a63ffcd52ab3bc800c34bf63d7b))
* **backend:** sign up with an email link that sets up the business (ZIF-25) ([#59](https://github.com/fjcloudaiconsulting/ziftbook/issues/59)) ([57747fd](https://github.com/fjcloudaiconsulting/ziftbook/commit/57747fddb0b6b166fcba9eb4f2e4056877f02de8))
* **frontend:** account screens (ZIF-25) ([#62](https://github.com/fjcloudaiconsulting/ziftbook/issues/62)) ([4a48c33](https://github.com/fjcloudaiconsulting/ziftbook/commit/4a48c333f5f439f544c3dad055bcc23020c0b24f))

## [0.7.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.6.0...v0.7.0) (2026-09-15)


### Features

* **backend:** count rate limits in Postgres (ZIF-25) ([#54](https://github.com/fjcloudaiconsulting/ziftbook/issues/54)) ([2f9bb62](https://github.com/fjcloudaiconsulting/ziftbook/commit/2f9bb62ec70bf408af08ed118da654c7876af4d5))
* **backend:** send single-use account links by email (ZIF-25) ([#55](https://github.com/fjcloudaiconsulting/ziftbook/issues/55)) ([31d8152](https://github.com/fjcloudaiconsulting/ziftbook/commit/31d81527d6596a2e8e2e39ab350e1a7f50ed99de))
* **backend:** store password credentials and email tokens (ZIF-25) ([#53](https://github.com/fjcloudaiconsulting/ziftbook/issues/53)) ([527d5a4](https://github.com/fjcloudaiconsulting/ziftbook/commit/527d5a4de2e51a4dc56d15d6255329ead58c3d2a))

## [0.6.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.5.0...v0.6.0) (2026-09-15)


### Features

* **backend:** add server-side sessions (ZIF-24) ([#48](https://github.com/fjcloudaiconsulting/ziftbook/issues/48)) ([8299b09](https://github.com/fjcloudaiconsulting/ziftbook/commit/8299b090b61af1c7fa8ad1e616895124cc889e94))
* **backend:** add users and memberships (ZIF-24) ([#45](https://github.com/fjcloudaiconsulting/ziftbook/issues/45)) ([7e5b268](https://github.com/fjcloudaiconsulting/ziftbook/commit/7e5b268082ffdafcfb41f45778a8f88448815b42))
* **backend:** resolve the session cookie and sign out (ZIF-24) ([#50](https://github.com/fjcloudaiconsulting/ziftbook/issues/50)) ([3cf82ea](https://github.com/fjcloudaiconsulting/ziftbook/commit/3cf82eacf0966d2ec453a11826c398f079d8d309))

## [0.5.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.4.0...v0.5.0) (2026-09-14)


### Features

* **backend:** connect the API to the database (ZIF-24) ([#43](https://github.com/fjcloudaiconsulting/ziftbook/issues/43)) ([c561f3a](https://github.com/fjcloudaiconsulting/ziftbook/commit/c561f3acd0d47c304147a2e5a13a353d846ec26d))
* **backend:** reject state-changing requests that aren't JSON (ZIF-24) ([#44](https://github.com/fjcloudaiconsulting/ziftbook/issues/44)) ([7227596](https://github.com/fjcloudaiconsulting/ziftbook/commit/72275966dc0e23b270ad0af62f5962b9ec56bdcf))

## [0.4.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.3.0...v0.4.0) (2026-09-14)


### Features

* **backend:** add the worker process ([#38](https://github.com/fjcloudaiconsulting/ziftbook/issues/38)) ([d11e3f5](https://github.com/fjcloudaiconsulting/ziftbook/commit/d11e3f59086eae62d20b16f8180f7ed037788e48))
* **backend:** send email through a tenant-isolated outbox ([#39](https://github.com/fjcloudaiconsulting/ziftbook/issues/39)) ([396024b](https://github.com/fjcloudaiconsulting/ziftbook/commit/396024b0b74a76c3b8d98ba34775b1d8640008dc))

## [0.3.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.2.0...v0.3.0) (2026-09-14)


### Features

* **backend:** add a jobs table with idempotent enqueue ([#34](https://github.com/fjcloudaiconsulting/ziftbook/issues/34)) ([8c513bd](https://github.com/fjcloudaiconsulting/ziftbook/commit/8c513bde985902625ecaec19b1d787d076abda74))
* **backend:** run due jobs with backoff, timeouts and staleness skips ([#35](https://github.com/fjcloudaiconsulting/ziftbook/issues/35)) ([3323fee](https://github.com/fjcloudaiconsulting/ziftbook/commit/3323fee61902b8c5c0b3c75be65afec79850c2df))

## [0.2.0](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.1.1...v0.2.0) (2026-09-14)


### Features

* **backend:** add tenants table with UUIDv7 ids ([#28](https://github.com/fjcloudaiconsulting/ziftbook/issues/28)) ([e0f69b8](https://github.com/fjcloudaiconsulting/ziftbook/commit/e0f69b8bf213dba5f07a14e3dbf5607b378dd115))
* **backend:** set tenant context per transaction with tenant_context ([#29](https://github.com/fjcloudaiconsulting/ziftbook/issues/29)) ([5692944](https://github.com/fjcloudaiconsulting/ziftbook/commit/5692944af1ad647d52c570d90335249a6ac1b2a0))

## [0.1.1](https://github.com/fjcloudaiconsulting/ziftbook/compare/v0.1.0...v0.1.1) (2026-09-14)


### Miscellaneous Chores

* release 0.1.1 to publish the first images ([#23](https://github.com/fjcloudaiconsulting/ziftbook/issues/23)) ([a1e1efa](https://github.com/fjcloudaiconsulting/ziftbook/commit/a1e1efac6c4edf0477f7878286aca0b722f1b6d4))

## 0.1.0 (2026-09-14)


### Features

* **api:** commit the OpenAPI contract with stable operation ids ([#9](https://github.com/fjcloudaiconsulting/ziftbook/issues/9)) ([cded68b](https://github.com/fjcloudaiconsulting/ziftbook/commit/cded68b7be411dd4186ef8c162b4305d1fdfbf9a))
* **api:** scaffold FastAPI app with health endpoint ([#7](https://github.com/fjcloudaiconsulting/ziftbook/issues/7)) ([635acbd](https://github.com/fjcloudaiconsulting/ziftbook/commit/635acbd130cee2f889d4090a56d152f3f906feef))
* **landing:** add coming-soon page in English, Dutch and Portuguese ([#4](https://github.com/fjcloudaiconsulting/ziftbook/issues/4)) ([2db8daf](https://github.com/fjcloudaiconsulting/ziftbook/commit/2db8dafced8e3ea7ee572f8c4e199f5a0b176bf2))
* **landing:** deploy to Cloudflare with www and https redirects as code ([#5](https://github.com/fjcloudaiconsulting/ziftbook/issues/5)) ([634454b](https://github.com/fjcloudaiconsulting/ziftbook/commit/634454b0be8c519eb64428165033b564a3c57c72))
* **web:** forward /api to the API at runtime and show its version ([#10](https://github.com/fjcloudaiconsulting/ziftbook/issues/10)) ([1d8a1de](https://github.com/fjcloudaiconsulting/ziftbook/commit/1d8a1dec70ba8d6304cbe571e85e1f9d6e30b964))
* **web:** scaffold Next.js app with English, Dutch and Portuguese routing ([#6](https://github.com/fjcloudaiconsulting/ziftbook/issues/6)) ([f159907](https://github.com/fjcloudaiconsulting/ziftbook/commit/f159907a894f0ea3d8188ac4416c9b4dd05eb584))
