/**
 * frontend/js/api.js
 * Centralized API client. All pages import this module.
 * Wraps fetch() with error handling and base URL resolution.
 */

const API_BASE = window.location.origin + "/api/v1";

/** Show a toast notification (referenced by all pages). */
function showToast(message, type = "info", duration = 3500) {
  const colours = {
    info:    "bg-blue-600",
    success: "bg-green-600",
    error:   "bg-red-600",
    warning: "bg-yellow-600 text-gray-900",
  };
  const toast = document.createElement("div");
  toast.className = `fixed bottom-6 right-6 z-50 px-5 py-3 rounded-xl shadow-2xl
                     text-white text-sm font-medium transition-all duration-300
                     ${colours[type] ?? colours.info}`;
  toast.textContent = message;
  document.body.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    setTimeout(() => toast.remove(), 300);
  }, duration);
}

/** Core fetch wrapper — throws on HTTP error. */
async function apiFetch(path, options = {}) {
  const res = await fetch(API_BASE + path, {
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "API hatası");
  }
  return res.json();
}

// ── Simulation ────────────────────────────────────────────────────────────────
const Api = {
  simulateMatch(saveId, fixtureId, seasonLabel = "2025/26", seed = null, persist = false) {
    return apiFetch("/simulate/match", {
      method:  "POST",
      body: JSON.stringify({ save_id: saveId, fixture_id: fixtureId,
                              season_label: seasonLabel, seed, persist }),
    });
  },

  // ── Career / Transfer ──────────────────────────────────────────────────────
  createTransferOffer(payload) {
    return apiFetch("/career/transfer/create", { method: "POST", body: JSON.stringify(payload) });
  },
  evaluateClubOffer(saveId, negotiationId, gameDate) {
    return apiFetch("/career/transfer/evaluate-club", {
      method: "POST",
      body: JSON.stringify({ save_id: saveId, negotiation_id: negotiationId, game_date: gameDate }),
    });
  },
  evaluatePlayerOffer(payload) {
    return apiFetch("/career/transfer/evaluate-player", { method: "POST", body: JSON.stringify(payload) });
  },
  runMedical(saveId, negotiationId, rngSeed = null) {
    return apiFetch("/career/transfer/medical", {
      method: "POST",
      body: JSON.stringify({ save_id: saveId, negotiation_id: negotiationId, rng_seed: rngSeed }),
    });
  },
  completeTransfer(payload) {
    return apiFetch("/career/transfer/complete", { method: "POST", body: JSON.stringify(payload) });
  },
  createLoan(payload) {
    return apiFetch("/career/loan/create", { method: "POST", body: JSON.stringify(payload) });
  },
  recallLoan(payload) {
    return apiFetch("/career/loan/recall", { method: "POST", body: JSON.stringify(payload) });
  },
  updateSquad(payload) {
    return apiFetch("/career/squad/update", { method: "POST", body: JSON.stringify(payload) });
  },

  // ── Data ──────────────────────────────────────────────────────────────────
  getClubs(saveId)               { return apiFetch(`/data/clubs/${saveId}`); },
  getClubSquad(saveId, clubId)   { return apiFetch(`/data/clubs/${saveId}/${clubId}/squad`); },
  getClubFinances(saveId, clubId){ return apiFetch(`/data/clubs/${saveId}/${clubId}/finances`); },
  getPlayer(saveId, playerId)    { return apiFetch(`/data/players/${saveId}/${playerId}`); },
  getStandings(saveId, seasonId) { return apiFetch(`/data/standings/${saveId}/${seasonId}`); },
  getCompetitions(saveId)        { return apiFetch(`/data/competitions/${saveId}`); },

  // ── Achievements ──────────────────────────────────────────────────────────
  getAchievements(saveId)        { return apiFetch(`/achievements/${saveId}`); },

  // ── Health ────────────────────────────────────────────────────────────────
  health()                       { return apiFetch("/health"); },
};

// Expose helpers globally for inline scripts
window.Api = Api;
window.showToast = showToast;
