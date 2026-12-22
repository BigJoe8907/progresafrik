/** @odoo-module **/

import { registry } from "@web/core/registry";

/**
 * Émet un bip sonore quand une nouvelle activité est assignée à
 * l'utilisateur connecté (réception à valider, retour à confirmer,
 * production à déclarer, etc.). Le son est généré par le navigateur
 * (Web Audio API) : aucun fichier son à embarquer.
 */
const activityBeepService = {
    dependencies: ["bus_service"],
    start(env, { bus_service }) {
        let audioCtx = null;

        function beepOnce(freq, when, duration) {
            const osc = audioCtx.createOscillator();
            const gain = audioCtx.createGain();
            osc.connect(gain);
            gain.connect(audioCtx.destination);
            osc.type = "sine";
            osc.frequency.value = freq;
            gain.gain.setValueAtTime(0.0001, when);
            gain.gain.exponentialRampToValueAtTime(0.25, when + 0.02);
            gain.gain.exponentialRampToValueAtTime(0.0001, when + duration);
            osc.start(when);
            osc.stop(when + duration);
        }

        function beep() {
            try {
                const Ctx = window.AudioContext || window.webkitAudioContext;
                if (!Ctx) {
                    return;
                }
                audioCtx = audioCtx || new Ctx();
                if (audioCtx.state === "suspended") {
                    audioCtx.resume();
                }
                const t = audioCtx.currentTime;
                // Double bip pour être bien audible.
                beepOnce(880, t, 0.18);
                beepOnce(1175, t + 0.22, 0.22);
            } catch (e) {
                // Silencieux si le navigateur bloque l'audio.
            }
        }

        bus_service.subscribe("mail.activity/updated", (payload) => {
            if (payload && payload.activity_created) {
                beep();
            }
        });
        bus_service.start();
    },
};

registry.category("services").add("atelier_activity_beep", activityBeepService);
