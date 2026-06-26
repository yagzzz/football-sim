# Football-Sim — Research &amp; Design Foundation

Goal: build a football (soccer) simulator whose **match realism** — how players decide, move, and how matches statistically resolve — exceeds EA Sports FC 26, drawing on what works in Football Manager, RoboCup, Google Research Football/DeepMind, and real-world football analytics. This document is the synthesis of deep research across three tracks: (1) existing simulation engines/games, (2) AI &amp; physics techniques, (3) football analytics &amp; real-world data. Full per-track findings are long; this file keeps the actionable core. Ask for the raw agent reports if more depth is needed on any subsection.

---

## 1. The central lesson, repeated by every serious system studied

**Decouple "what a player decides to do" from "how that looks."**

- Football Manager: proprietary decision engine (Match Engine) is completely separate from the renderer — FM26 swapped the renderer to Unity and explicitly kept the "brain" untouched.
- EA Sports FC: FC IQ (decision/tactics layer) vs. HyperMotionV (ML-driven animation layer) are separate systems.
- RoboCup: agent decision logic (separate OS process per player) vs. SimSpark/ODE physics (separate simulation server).

This is the single highest-leverage architectural decision for this project: **build the decision/probability engine first, headless, validated against statistics — treat visualization as a swappable layer added later.** This also means we don't need to solve 3D graphics/animation to validate whether the simulation itself is realistic.

## 2. Why FC26-style games feel unrealistic (concrete, not vibes)

- **Scoreline inflation**: community/press criticism repeatedly cites 5–10 goal matches as common; real football averages ~2.5–3 total goals and ~25–30 shots/match. This is a symptom of *not validating shot/goal probabilities against real statistical distributions*.
- **Hidden "drama" variables**: the FIFA 21 scripting/"Dynamic Difficulty Adjustment" lawsuit (later withdrawn) shows the reputational cost of opaque momentum/comeback mechanics. Any scoreline drama in our engine must emerge from *inspectable* per-entity state (fatigue, morale, tactical drift), never a hidden global multiplier.
- **Omniscient AI dressed up with execution noise**: both FM and EA FC give AI players effectively perfect global information and only add randomness at the execution/attribute level. RoboCup is the rigorous counterexample — each agent gets noisy, distance- and attention-limited perception. This is a real, implementable differentiator.
- **Physical-attribute dominance as a decision-quality crutch**: FM's own community has identified that when tactical/decision modeling isn't smart enough, raw pace/dribbling becomes the AI's path of least resistance, skewing outcomes toward "fastest team wins." Must be explicitly capped/contextualized.
- **Discoverable AI exploits ("meta tactics")**: EA FC's defensive AI has stable, well-documented failure modes (community-curated "meta tactics" content economy). FM's exploits tend to be attribute-economy imbalances, not literal pathfinding bugs — a sign of a more robust underlying model.
- **Overselling visual fidelity beyond what the pipeline reliably delivers**: eFootball's 2021 relaunch (worst-reviewed Steam game at the time — uncanny faces, broken physics) vs. FM's openly non-photorealistic but internally consistent 3D engine. Lesson: stylized-but-coherent beats realistic-but-broken. We should not chase photorealism we can't sustain.

## 3. Recommended core architecture

**A. Possession → Chance → Shot-quality → Goal event chain**, not direct scoreline sampling.
This is the natural synthesis of match-level statistical models (Dixon-Coles) and shot-level models (xG), and mirrors how FM (per-slice decisions) and RoboCup (per-cycle resolution) already work implicitly. Far more inspectable/tunable than EA FC's apparent crude "roll two bounded random numbers" quick-sim approach.

**B. Two-stage attempt → execution probability model for every player action** (pass, shot, tackle, dribble), not flat stat lookups or single dice rolls.
- *Attempt stage*: which action does the player consider, given role + situation + a small set of attributes (e.g. Passing + Work Rate → likelihood of attempting a given pass).
- *Execution stage*: a different attribute combination determines success probability (e.g. Passing + Decisions → completion rate).
- RoboCup's kick/tackle models show this can be fully continuous and multi-factor: e.g. tackle failure probability as `(Δx/tackle_dist)^6 + (Δy/tackle_width)^6`, kick power degraded continuously by ball-to-body angle and foot-to-ball distance. This level of continuous, physically-motivated probability shaping (vs. coarse buckets) is very achievable and a clear improvement over typical attribute-multiplication formulas.

**C. Per-agent noisy/bandwidth-limited perception**, not shared omniscient game state.
RoboCup's model: positional noise that grows with distance (and, in the modern model, with angular offset from gaze direction), plus a view-cone width/refresh-rate tradeoff (narrow+frequent vs. wide+infrequent). Implementing even a simplified version of this (distance-based positional noise + a forward-facing attention cone) would be a genuine, demonstrable differentiator over both FM and EA FC, which effectively use global ground truth.

**D. Attribute model**: synthesize FM + EA FC + real stats.
- FM pattern: hidden single scalar "Current Ability"/"Potential Ability" per player, driving a richer set of visible, position-weighted sub-attributes (Technical/Mental/Physical, 1–20 scale), plus hidden modifiers (Consistency, Injury Proneness) that affect *variance* not peak skill.
- EA FC pattern: position-dependent weighted rollup of granular attributes into a single comparable OVR number, plus a separate "reputation" bonus for non-ability factors (hype/profile).
- **The differentiator neither incumbent actually does**: ground the *initial* attribute values for real players in actual statistical data (per-90 stats, StatsBomb-derived advanced metrics: xG/90, xT contribution, pressures, progressive carries) instead of subjective scout/human-judgment numbers. This is directly buildable from free open data (see §5).
- Guard explicitly against physical-attribute dominance (§2) — cap how much pace/dribbling can compensate for poor positioning/decision attributes in the execution-stage formulas.

**E. No hidden global drama variables.** Comebacks/momentum must emerge from per-entity fatigue, morale, and tactical-instruction drift under scoreline pressure (e.g., a losing team's manager-AI pushing fullbacks higher), never a hidden multiplier nudging dice rolls.

**F. Validate against real statistical distributions, not playtesting feel.**
Fit Dixon-Coles + Elo to historical results, run thousands of simulated matches between comparably-rated sides, and statistically test (not eyeball) whether the scoreline/shot-count/xG distributions match what real football produces for teams of that relative strength. This single discipline is plausibly the biggest realism unlock available and is cheap to implement (see §5).

## 4. What to explicitly avoid building (low ROI for this project's goals)

- **Full-team mocap (HyperMotion-style)**: requires Xsens suits across 22 players in live competitive matches, hundreds of millions of frames — not a solo/small-team option. Use UE5's native Motion Matching (free, ships in UE5.4+) + Mixamo/Rokoko/DeepMotion markerless capture for individual locomotion instead — "doesn't look canned" without a mocap budget.
- **Full 11v11 emergent self-play RL** (TiZero/DeepMind-quality): needs 2–3 orders of magnitude more compute than a hobbyist budget (TiZero: 45 days, 800 CPUs + 2 A100s; DeepMind's 2v2 humanoid work: 80B steps, 6 weeks on TPU pods). Reserve RL for *small-scale tactical flavor* layers (2v2/3v3 micro-behaviors, corner-kick positioning, give-and-go variety) trained on a single consumer GPU, sitting on top of a scripted/utility-AI macro-strategy backbone (which stays reliable, patchable, and exploit-safe).
- **Biomechanical muscle simulation (OpenSim-style)**: no shipped game uses this; it's a research/clinical tool, not a real-time technique.
- **RoboCup 3D's NAO-based humanoid control stack**: wrong morphology (58cm robot proportions, not human), not transferable. If pursuing torque-driven (not animation-clip-driven) locomotion later, DeepMind's human-proportioned MuJoCo work or FC Portugal's "PPO + Proximal Symmetry Loss residual on an analytical baseline" methodology are far better templates than anything from RoboCup 3D directly.
- **Photorealistic player likeness/face capture**: eFootball 2021 is the cautionary tale — partial photorealism reads worse than honest stylization when it's inconsistent.

## 5. Real-world data &amp; statistical models to ground the simulation (all free/open)

| Need | Source / Model | Notes |
|---|---|---|
| Match-level goal distribution ground truth | **Dixon-Coles model** (1997) — Poisson goals with attack/defense team strength + home advantage + a ρ correction for low-score correlation | Standard betting-market baseline; fit via MLE on historical results; use as the statistical acceptance test for simulated scorelines |
| Continuously-updating team strength | **Elo, clubelo.com methodology** — logistic win-probability curve, K=20, goal-difference-scaled updates, self-recalibrating home-advantage term | Good for season-long drift and cross-league comparability (promotion/relegation strength continuity) |
| Per-shot goal probability | **xG models** — logistic regression or GBM over shot location/angle/body part/assist type/pressure | A simple distance+angle+body-part model gets ~0.89 correlation with StatsBomb's own xG; use as the shot-quality weighting inside the chance→goal step (§3A) instead of flat shot-success probabilities |
| Passing/possession-value AI weighting | **Expected Threat (xT)** (Karun Singh) — Markov reward process over a pitch grid, converges in ~5 iterations; or **VAEP** (via `socceraction` package) for valuing defensive actions too | Lets passing AI "want" the right things (progressive passes into the box) without hand-tuned weights |
| Off-ball positioning / spatial realism | **Pitch control** (William Spearman's model, used by Liverpool FC) — time-to-intercept + arrival-probability sigmoid + ball-control conquest rate, integrated over the pitch; cheaper approximation: **Voronoi diagrams** (nearest-player-only, ignores velocity) | `LaurieOnTracking` GitHub repo (Friends of Tracking) has a full working reference implementation against free Metrica tracking data — read directly rather than re-deriving from the paper |
| Event-level training/calibration data | **StatsBomb open data** (github.com/statsbomb/open-data) — La Liga, Champions League, multiple World Cups/Euros, women's competitions; free with attribution | Best free corpus for fitting xG, pass-completion curves, defensive-pressure distributions |
| Tracking data (rare, free) | **Metrica Sports sample data** (3 full matches, raw player X/Y) | Only free tracking dataset of its kind; use as the validation set for any pitch-control/spatial model |
| Player attribute seeding | FBref-derived Kaggle datasets (per-90 stats, 250+ columns), free Wyscout academic dataset (Pappalardo et al., CC BY 4.0, different season coverage than StatsBomb) | Bulk-seed real player attributes from actual stats rather than invented numbers |
| Tooling | `socceraction` (xT/VAEP), `kloppy` (data format standardization across providers), `mplsoccer` (pitch visualization) — all free Python packages | Use directly rather than rebuilding parsers |

## 6. Phased build plan (recommended)

1. **Headless statistical core**: implement Dixon-Coles + Elo, validate against real historical results (StatsBomb open data). No graphics, no per-player simulation yet — just "given two team strengths, produce realistic scorelines."
2. **Event-chain match engine**: possession → chance generation → xG-weighted shot → goal, still abstracted (no full player positions needed yet), validated against real shot-count/xG distributions.
3. **Per-player attribute &amp; decision model**: introduce the FM/EA-FC-synthesis attribute system (§3D), two-stage attempt→execution probability formulas (§3B) for pass/shot/tackle/dribble, still on an abstracted pitch (zones, not continuous coordinates).
4. **Spatial layer**: continuous pitch coordinates, pitch control/Voronoi-driven off-ball movement and pass-option scoring, xT-weighted decision-making.
5. **Per-agent perception model**: add RoboCup-style distance/attention-based noise instead of global ground truth — the key differentiator vs. both FM and EA FC.
6. **Visualization layer** (kept fully decoupled per §1): start with a 2D tactical view (cheap, immediately validates the simulation is interesting to watch) before any 3D/animation investment. If 3D is pursued later, use UE5's native Motion Matching + IK + ragdoll rather than building animation tech from scratch.
7. **Optional RL flavor layer**: once the scripted/statistical core is solid and validated, layer small-scale self-play RL (GRF-style checkpoint rewards, MAPPO) on top for specific micro-behaviors (corners, 2v2 pressing, give-and-go variety) — never as the primary decision-making system.

## 7. Open decision for the project (needs a human call before deep implementation)

The research above is agnostic to one major fork that changes the tech stack significantly:

- **(a) Text/statistical + 2D tactical visualization** (Football-Manager-style) — fastest path to "more realistic than FC26" since realism there is almost entirely about the decision/probability model, which is exactly what this research optimizes for. Achievable solo.
- **(b) Full 3D visual game** — realism of *outcomes* uses the same engine from (a), but adds a massive, separate animation/rendering workstream (UE5 + Motion Matching + IK + ragdoll, markerless mocap tooling). Feasible in scoped pieces, not as a from-scratch AAA competitor.
- **(c) Hybrid/phased** — build (a) fully first (per the roadmap above), add 3D visualization later as a presentation layer over the same validated decision engine, exactly how FM and EA FC both keep these layers separate internally.

Recommendation: **(c)**, default to text/2D-statistical depth first, since it's where "more realistic than FC26" is actually won or lost, and visual fidelity is correctly treated everywhere in this research as a separable, later concern.

---

### Key sources (non-exhaustive — see full agent reports for complete bibliography)
- Football Manager: footballmanager.com dev blogs (FM21 Match Engine AI, FM26 features), FM-Arena community deep-dive on meta attributes
- EA Sports FC: Xsens/EA HyperMotion technical posts, EA FC25 "FC IQ" pitch notes, EA forums realism criticism threads, FIFA 21 scripting lawsuit coverage
- RoboCup: rcsoccersim official docs (2D league soccer server spec), RoboCup 3D Simulation League (Wikipedia + SimSpark/ODE), arXiv:1412.5711 (simulation leagues survey)
- Google Research Football: arXiv:1907.11180 (Kurach et al.), TiZero (AAMAS 2023), GRF_MARL toolkit
- DeepMind: TacticAI (Nature Communications 2024), "Game Plan" (JAIR 2021), Liu et al. ICLR 2019 / Science Robotics 2022 (emergent multi-agent football coordination)
- Analytics: Dixon &amp; Coles (1997), Karun Singh's xT writeup, William Spearman pitch control model, StatsBomb open-data repo, Friends of Tracking (`LaurieOnTracking`, `SoccermaticsForPython`), `socceraction`/`kloppy`/`mplsoccer`
- Open-source prior art: `ZOXEXIVO/open-football` (Rust, FM-style autonomous engine with xG mapping), `atas76/openengine` (Java, tracking-data-driven), Hattrick Bayesian-network reverse-engineering paper (arXiv:2504.09499)
