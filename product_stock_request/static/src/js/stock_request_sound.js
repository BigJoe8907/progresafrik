/** @odoo-module **/

import { registry } from "@web/core/registry";

/**
 * Service qui écoute le bus temps réel : lorsqu'une demande de stock est
 * soumise (ou une réception refusée), le magasinier connecté reçoit un bip
 * sonore + une notification à l'écran.
 *
 * Le son est généré via la Web Audio API (oscillateur) — aucun fichier
 * audio à embarquer. Selon la politique d'autoplay du navigateur, le son
 * peut nécessiter une première interaction de l'utilisateur avec la page.
 */
const stockRequestSoundService = {
    dependencies: ["bus_service", "notification"],
    start(env, { bus_service, notification }) {
        let audioCtx = null;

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
                // Deux brèves impulsions pour un "bip-bip" reconnaissable.
                const playTone = (start, duration) => {
                    const osc = audioCtx.createOscillator();
                    const gain = audioCtx.createGain();
                    osc.connect(gain);
                    gain.connect(audioCtx.destination);
                    osc.type = "sine";
                    osc.frequency.value = 880;
                    gain.gain.setValueAtTime(0.25, audioCtx.currentTime + start);
                    osc.start(audioCtx.currentTime + start);
                    osc.stop(audioCtx.currentTime + start + duration);
                };
                playTone(0, 0.18);
                playTone(0.25, 0.18);
            } catch (e) {
                // Son non disponible (autoplay bloqué) : on ignore.
            }
        }

        bus_service.subscribe("product_stock_request.new_request", (payload) => {
            beep();
            notification.add(
                (payload && payload.message) ||
                    "Nouvelle demande de stock à vérifier.",
                {
                    title: "Demande de stock",
                    type: "warning",
                    sticky: true,
                }
            );
        });
        bus_service.start();
    },
};

registry.category("services").add("product_stock_request.sound", stockRequestSoundService);
