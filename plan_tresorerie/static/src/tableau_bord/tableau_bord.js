import { Component, markup, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { cookie } from "@web/core/browser/cookie";
import { getCustomColor } from "@web/core/colors/colors";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { formatMonetary } from "@web/views/fields/formatters";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const MODELE_PLAN = "tresorerie.plan";
const MODELE_FLUX = "tresorerie.flux";

/**
 * Couleurs : une teinte par grandeur, la meme dans tous les graphiques
 * (solde = bleu, decaissements = orange, encaissements = turquoise). Le rouge
 * est reserve a l'alerte et toujours accompagne d'une icone et d'un libelle.
 */
function couleurs() {
    const theme = cookie.get("color_scheme");
    return {
        solde: getCustomColor(theme, "#257de0", "#338ced"),
        soldeFond: getCustomColor(theme, "rgba(37,125,224,0.08)", "rgba(51,140,237,0.14)"),
        sorties: getCustomColor(theme, "#f47230", "#e76624"),
        entrees: getCustomColor(theme, "#00b894", "#00a888"),
        critique: "#dc3c3d",
        encre: getCustomColor(theme, "#191919", "#efefef"),
        encre2: getCustomColor(theme, "#666666", "#9c9c9c"),
        grille: getCustomColor(theme, "#e7e7e7", "#303030"),
        axe: getCustomColor(theme, "#c2c2c2", "#474747"),
    };
}

const ICONES_COMPTE = {
    banque: "fa-university",
    mobile_money: "fa-mobile",
    caisse: "fa-money",
    reserve: "fa-archive",
    mandat: "fa-handshake-o",
    transit: "fa-exchange",
};

const STATUTS_JOUR = {
    cloture: { libelle: _t("Cloture"), icone: "fa-check", classe: "o_tdb_statut_bon" },
    en_cours: { libelle: _t("Caisse ouverte"), icone: "fa-clock-o", classe: "o_tdb_statut_attention" },
    a_prevoir: { libelle: _t("Prevision"), icone: "fa-circle-o", classe: "o_tdb_statut_neutre" },
};

const FIABILITES = {
    ok: { icone: "fa-check-circle", classe: "o_tdb_statut_bon" },
    non_rapproche: { icone: "fa-exclamation-circle", classe: "o_tdb_statut_attention" },
    releve_ancien: { icone: "fa-exclamation-circle", classe: "o_tdb_statut_attention" },
    aucun_releve: { icone: "fa-times-circle", classe: "o_tdb_statut_critique" },
    sans_objet: { icone: "fa-minus-circle", classe: "o_tdb_statut_neutre" },
};

const GRAVITES = {
    bloquant: { icone: "fa-exclamation-triangle", classe: "o_tdb_statut_critique", libelle: _t("Bloquant") },
    attention: { icone: "fa-exclamation-circle", classe: "o_tdb_statut_attention", libelle: _t("Attention") },
    info: { icone: "fa-info-circle", classe: "o_tdb_statut_neutre", libelle: _t("Information") },
};

export class TableauBordTresorerie extends Component {
    static template = "plan_tresorerie.TableauBord";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.icones = ICONES_COMPTE;
        this.statutsJour = STATUTS_JOUR;
        this.fiabilites = FIABILITES;
        this.gravites = GRAVITES;

        this.refSolde = useRef("graphSolde");
        this.refFlux = useRef("graphFlux");
        this.refRubriques = useRef("graphRubriques");
        this.graphiques = [];

        // Retour par le fil d'Ariane : on retrouve la version et les vues
        // choisies.
        const memoire = this.props.state || {};
        this.state = useState({
            data: null,
            erreur: null,
            planId: memoire.planId || false,
            chargement: false,
            actualisation: false,
            vueSolde: memoire.vueSolde || "graphique",
            sensRubriques: memoire.sensRubriques || "sortie",
            perimetre: memoire.perimetre || "tout",
            granularite: memoire.granularite || "semaines",
            noteEdition: false,
            noteTexte: "",
            occupe: false,
        });
        useSetupAction({
            getLocalState: () => ({
                planId: this.state.planId,
                vueSolde: this.state.vueSolde,
                sensRubriques: this.state.sensRubriques,
                perimetre: this.state.perimetre,
                granularite: this.state.granularite,
            }),
        });
        this.requete = 0;

        onWillStart(() => Promise.all([loadBundle("web.chartjs_lib"), this.charger()]));

        useEffect(
            () => {
                this.dessiner();
                return () => this.effacer();
            },
            () => [
                this.state.data,
                this.state.vueSolde,
                this.state.sensRubriques,
                this.state.perimetre,
                this.state.granularite,
            ]
        );
    }

    // ------------------------------------------------------------------
    // Donnees
    // ------------------------------------------------------------------
    async charger() {
        // Seule la derniere demande compte (changements de version rapides).
        const requete = ++this.requete;
        this.state.chargement = true;
        try {
            const data = await this.orm.call(MODELE_PLAN, "get_tableau_bord", [], {
                plan_id: this.state.planId || false,
            });
            if (requete === this.requete) {
                this.state.data = data;
                this.state.erreur = null;
            }
        } catch (erreur) {
            if (requete === this.requete) {
                this.state.erreur =
                    erreur?.data?.message || erreur?.message || _t("Le tableau de bord n'a pas pu etre charge.");
            }
        } finally {
            if (requete === this.requete) {
                this.state.chargement = false;
            }
        }
    }

    async changerVersion(ev) {
        this.state.planId = parseInt(ev.target.value) || false;
        await this.charger();
    }

    async actualiser() {
        const plan = this.plan;
        if (!plan || this.state.actualisation) {
            return;
        }
        this.state.actualisation = true;
        try {
            await this.orm.call(MODELE_PLAN, "action_actualiser", [[plan.id]]);
            await this.charger();
            this.notification.add(_t("Plan recalcule."), { type: "success" });
        } finally {
            this.state.actualisation = false;
        }
    }

    get d() {
        return this.state.data || {};
    }

    get plan() {
        return this.d.plan;
    }

    get estCourant() {
        return this.plan && this.plan.state === "courant";
    }

    // ------------------------------------------------------------------
    // Mise en forme
    // ------------------------------------------------------------------
    fmt(valeur) {
        return formatMonetary(valeur || 0, { currencyId: this.d.currency_id });
    }

    fmtCourt(valeur, decimales = 0) {
        const options = { currencyId: this.d.currency_id, humanReadable: true };
        if (decimales) {
            options.digits = [16, decimales];
        }
        return formatMonetary(valeur || 0, options);
    }

    /** Graduation d'axe : « 10M », « 1,5M », « 500k » (une decimale si besoin). */
    fmtGraduation(valeur) {
        const absolu = Math.abs(valeur);
        const unite = absolu >= 1e6 ? 1e6 : absolu >= 1e3 ? 1e3 : 1;
        return this.fmtCourt(valeur, valeur % unite === 0 ? 0 : 1);
    }

    fmtSigne(valeur) {
        const texte = this.fmt(Math.abs(valeur || 0));
        if (Math.round(valeur || 0) === 0) {
            return texte;
        }
        return (valeur > 0 ? "+ " : "- ") + texte;
    }

    get joursParSemaine() {
        const jours = this.d.jours || [];
        return [jours.slice(0, 7), jours.slice(7, 14)].filter((s) => s.length);
    }

    get totalComptes() {
        return (this.d.comptes || [])
            .filter((c) => c.inclure_total)
            .reduce((total, c) => total + c.disponible, 0);
    }

    /** Fonds en transit des comptes retenus : la tuile « Tresorerie
     *  disponible » les compte, le total des comptes doit donc les montrer. */
    get totalTransit() {
        return (this.d.comptes || [])
            .filter((c) => c.inclure_total)
            .reduce((total, c) => total + (c.en_transit || 0), 0);
    }

    get rubriques() {
        return (this.d.rubriques || {})[this.state.sensRubriques] || [];
    }

    /** Vue « banques seules » demandee et disponible. */
    get banquesSeules() {
        return this.state.perimetre === "banques" && !!this.d.banques;
    }

    get parMois() {
        return this.state.granularite === "mois" && !!(this.d.mois || []).length;
    }

    /**
     * Les periodes affichees (semaines ou mois), avec leurs montants pour le
     * perimetre choisi : libelles du plan, chiffres des banques si besoin.
     */
    get periodes() {
        const cle = this.parMois ? "mois" : "semaines";
        const base = this.d[cle] || [];
        if (!this.banquesSeules) {
            return base;
        }
        const banques = this.d.banques[cle] || [];
        return base.map((p, i) => ({ ...p, ...(banques[i] || {}) }));
    }

    get nomPeriodes() {
        return this.parMois ? _t("mois") : _t("semaines");
    }

    get syntheseHtml() {
        return markup((this.d.synthese && this.d.synthese.html) || "");
    }

    // ------------------------------------------------------------------
    // Graphiques (Chart.js, charge a la demande)
    // ------------------------------------------------------------------
    effacer() {
        for (const graphique of this.graphiques) {
            graphique.destroy();
        }
        this.graphiques = [];
    }

    dessiner() {
        this.effacer();
        if (!this.plan || !this.d.semaines?.length) {
            return;
        }
        const c = couleurs();
        if (this.refSolde.el) {
            this.graphiques.push(this.graphSolde(this.refSolde.el, c));
        }
        if (this.refFlux.el) {
            this.graphiques.push(this.graphFlux(this.refFlux.el, c));
        }
        if (this.refRubriques.el && this.rubriques.length) {
            this.graphiques.push(this.graphRubriques(this.refRubriques.el, c));
        }
    }

    fondCarte(canvas) {
        const carte = canvas.closest(".o_tdb_carte");
        return carte ? getComputedStyle(carte).backgroundColor : "#ffffff";
    }

    axeMontants(c) {
        return {
            border: { display: false },
            grid: {
                color: (ctx) => (ctx.tick && ctx.tick.value === 0 ? c.axe : c.grille),
                lineWidth: (ctx) => (ctx.tick && ctx.tick.value === 0 ? 1.5 : 1),
            },
            ticks: {
                color: c.encre2,
                maxTicksLimit: 6,
                callback: (valeur) => this.fmtGraduation(valeur),
            },
        };
    }

    infobulle(c) {
        return {
            backgroundColor: c.encre,
            titleColor: getCustomColor(cookie.get("color_scheme"), "#ffffff", "#191919"),
            bodyColor: getCustomColor(cookie.get("color_scheme"), "#ffffff", "#191919"),
            padding: 10,
            cornerRadius: 6,
            boxPadding: 4,
            usePointStyle: true,
        };
    }

    graphSolde(canvas, c) {
        const semaines = this.periodes;
        const seuils = semaines.map((s) => s.seuil || 0);
        const fond = this.fondCarte(canvas);
        const jeux = [
            {
                label: this.parMois ? _t("Solde de fin de mois") : _t("Solde de fin de semaine"),
                data: semaines.map((s) => s.solde_final),
                borderColor: c.solde,
                backgroundColor: c.soldeFond,
                borderWidth: 2,
                tension: 0.3,
                fill: "origin",
                pointRadius: 4.5,
                pointHoverRadius: 6,
                pointBorderWidth: 2,
                pointBorderColor: fond,
                pointBackgroundColor: semaines.map((s) => (s.alerte ? c.critique : c.solde)),
                pointStyle: semaines.map((s) => (s.alerte ? "triangle" : "circle")),
            },
        ];
        if (seuils.some((seuil) => seuil)) {
            jeux.push({
                label: this.banquesSeules ? _t("Minimum des comptes bancaires") : _t("Seuil d'alerte"),
                data: seuils,
                borderColor: c.encre2,
                borderWidth: 1.5,
                borderDash: [6, 4],
                pointRadius: 0,
                pointHoverRadius: 0,
                stepped: "middle",
                fill: false,
            });
        }
        return new Chart(canvas, {
            type: "line",
            data: { labels: semaines.map((s) => [s.court, s.du_court]), datasets: jeux },
            options: {
                maintainAspectRatio: false,
                animation: { duration: 300 },
                interaction: { mode: "index", intersect: false },
                scales: {
                    x: { grid: { display: false }, border: { color: c.axe }, ticks: { color: c.encre2 } },
                    y: { ...this.axeMontants(c), beginAtZero: true },
                },
                plugins: {
                    legend: {
                        display: jeux.length > 1,
                        position: "top",
                        align: "end",
                        labels: { color: c.encre2, usePointStyle: true, boxWidth: 8, boxHeight: 8 },
                    },
                    tooltip: {
                        ...this.infobulle(c),
                        callbacks: {
                            title: (items) => semaines[items[0].dataIndex].libelle,
                            label: (item) => `${item.dataset.label} : ${this.fmt(item.raw)}`,
                            afterBody: (items) => {
                                const s = semaines[items[0].dataIndex];
                                const lignes = [
                                    `${_t("Encaissements")} : ${this.fmt(s.encaissements)}`,
                                    `${_t("Decaissements")} : ${this.fmt(s.decaissements)}`,
                                ];
                                if (s.motif) {
                                    lignes.push(`⚠ ${s.motif}`);
                                }
                                return lignes;
                            },
                        },
                    },
                },
                onClick: (ev, elements) => {
                    if (elements.length) {
                        this.ouvrirSemaine(semaines[elements[0].index]);
                    }
                },
                onHover: (ev, elements) => {
                    ev.native.target.style.cursor = elements.length ? "pointer" : "default";
                },
            },
        });
    }

    graphFlux(canvas, c) {
        const semaines = this.periodes;
        const barre = { borderRadius: 4, borderSkipped: "start", maxBarThickness: 16 };
        return new Chart(canvas, {
            type: "bar",
            data: {
                labels: semaines.map((s) => [s.court, s.du_court]),
                datasets: [
                    {
                        ...barre,
                        label: _t("Encaissements"),
                        data: semaines.map((s) => s.encaissements),
                        backgroundColor: c.entrees,
                        sens: "entree",
                    },
                    {
                        ...barre,
                        label: _t("Decaissements"),
                        data: semaines.map((s) => s.decaissements),
                        backgroundColor: c.sorties,
                        sens: "sortie",
                    },
                ],
            },
            options: {
                maintainAspectRatio: false,
                animation: { duration: 300 },
                interaction: { mode: "index", intersect: false },
                datasets: { bar: { categoryPercentage: 0.7, barPercentage: 0.9 } },
                scales: {
                    x: { grid: { display: false }, border: { color: c.axe }, ticks: { color: c.encre2 } },
                    y: { ...this.axeMontants(c), beginAtZero: true },
                },
                plugins: {
                    legend: {
                        position: "top",
                        align: "end",
                        labels: {
                            color: c.encre2,
                            usePointStyle: true,
                            pointStyle: "rectRounded",
                            boxWidth: 10,
                            boxHeight: 10,
                        },
                    },
                    tooltip: {
                        ...this.infobulle(c),
                        callbacks: {
                            title: (items) => semaines[items[0].dataIndex].libelle,
                            label: (item) => `${item.dataset.label} : ${this.fmt(item.raw)}`,
                            footer: (items) => {
                                const s = semaines[items[0].dataIndex];
                                return `${_t("Net")} : ${this.fmtSigne(s.encaissements - s.decaissements)}`;
                            },
                        },
                    },
                },
                onClick: (ev, elements, graphique) => {
                    if (!elements.length) {
                        return;
                    }
                    // Clic sur une barre : ce sens seul ; entre les barres : la semaine.
                    const barre = graphique.getElementsAtEventForMode(
                        ev,
                        "nearest",
                        { intersect: true },
                        false
                    )[0];
                    const sens = barre ? graphique.data.datasets[barre.datasetIndex].sens : null;
                    this.ouvrirSemaine(semaines[elements[0].index], sens);
                },
                onHover: (ev, elements) => {
                    ev.native.target.style.cursor = elements.length ? "pointer" : "default";
                },
            },
        });
    }

    graphRubriques(canvas, c) {
        const lignes = this.rubriques;
        const couleur = this.state.sensRubriques === "sortie" ? c.sorties : c.entrees;
        return new Chart(canvas, {
            type: "bar",
            data: {
                labels: lignes.map((l) => l.name),
                datasets: [
                    {
                        data: lignes.map((l) => l.montant),
                        backgroundColor: couleur,
                        borderRadius: 4,
                        borderSkipped: "start",
                        maxBarThickness: 14,
                    },
                ],
            },
            options: {
                indexAxis: "y",
                maintainAspectRatio: false,
                animation: { duration: 300 },
                scales: {
                    x: {
                        ...this.axeMontants(c),
                        beginAtZero: true,
                        ticks: {
                            ...this.axeMontants(c).ticks,
                            maxTicksLimit: 4,
                            maxRotation: 0,
                        },
                    },
                    y: {
                        grid: { display: false },
                        border: { color: c.axe },
                        ticks: {
                            color: c.encre,
                            callback(valeur) {
                                const libelle = this.getLabelForValue(valeur);
                                return libelle.length > 24 ? libelle.slice(0, 23) + "…" : libelle;
                            },
                        },
                    },
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        ...this.infobulle(c),
                        callbacks: {
                            title: (items) => lignes[items[0].dataIndex].name,
                            label: (item) => this.fmt(item.raw),
                        },
                    },
                },
                onClick: (ev, elements) => {
                    if (elements.length) {
                        this.ouvrirRubrique(lignes[elements[0].index]);
                    }
                },
                onHover: (ev, elements) => {
                    ev.native.target.style.cursor = elements.length ? "pointer" : "default";
                },
            },
        });
    }

    // ------------------------------------------------------------------
    // Navigation : chaque chiffre ouvre ce qui le justifie
    // ------------------------------------------------------------------
    ouvrirFlux(nom, domaine, contexte = {}) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: nom,
            res_model: MODELE_FLUX,
            views: [
                [false, "list"],
                [false, "pivot"],
                [false, "graph"],
                [false, "form"],
            ],
            domain: [["plan_id", "=", this.plan.id], ...domaine],
            context: contexte,
        });
    }

    /** Semaine ou mois : les flux de la periode, du perimetre affiche. */
    ouvrirSemaine(semaine, sens = null) {
        const domaine = semaine.au
            ? [["date", ">=", semaine.du], ["date", "<=", semaine.au]]
            : [["semaine", "=", semaine.du]];
        if (sens) {
            domaine.push(["sens", "=", sens]);
        }
        if (this.banquesSeules) {
            domaine.push("|", ["compte_id", "=", false], ["compte_id.type", "=", "banque"]);
        }
        this.ouvrirFlux(semaine.libelle, domaine, { search_default_groupby_rubrique: 1 });
    }

    ouvrirResteSemaine() {
        const reste = this.d.kpi.semaine_1;
        this.ouvrirFlux(_t("Reste a payer cette semaine"), [
            ["sens", "=", "sortie"],
            ["etat", "!=", "realise"],
            ["date", ">=", reste.du],
            ["date", "<=", reste.au],
        ], { search_default_groupby_priorite: 1 });
    }

    ouvrirPointBas() {
        const point = this.d.kpi.point_bas;
        const semaine = this.d.semaines.find((s) => s.solde_final === point.montant);
        if (semaine) {
            this.ouvrirSemaine(semaine);
        }
    }

    ouvrirJour(jour) {
        this.ouvrirFlux(jour.libelle, [["date", "=", jour.date]], { search_default_groupby_rubrique: 1 });
    }

    ouvrirRubrique(ligne) {
        const ids = ligne.rubrique_id ? [ligne.rubrique_id] : ligne.ids;
        this.ouvrirFlux(ligne.name, [
            ["rubrique_id", "in", ids],
            ["sens", "=", this.state.sensRubriques],
        ], { search_default_groupby_semaine: 1 });
    }

    ouvrirDecaissements() {
        const dec = this.d.decaissements;
        this.ouvrirFlux(_t("Prochains decaissements"), [
            ["sens", "=", "sortie"],
            ["etat", "!=", "realise"],
            ["date", ">=", dec.du],
            ["date", "<=", dec.au],
        ]);
    }

    async ouvrirLigneFlux(ligne) {
        if (ligne.source) {
            const action = await this.orm.call(MODELE_FLUX, "action_ouvrir_source", [[ligne.id]]);
            return this.action.doAction(action);
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: MODELE_FLUX,
            res_id: ligne.id,
            views: [[false, "form"]],
        });
    }

    async ouvrirAnomalie(ligne) {
        if (ligne.source) {
            const action = await this.orm.call("tresorerie.anomalie", "action_ouvrir_source", [[ligne.id]]);
            return this.action.doAction(action);
        }
        return this.ouvrirAnomalies();
    }

    async ouvrirAnomalies() {
        const action = await this.orm.call(MODELE_PLAN, "action_voir_anomalies", [[this.plan.id]]);
        this.action.doAction(action);
    }

    ouvrirPlan() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: MODELE_PLAN,
            res_id: this.plan.id,
            views: [[false, "form"]],
        });
    }

    ouvrirComptes() {
        this.action.doAction("plan_tresorerie.action_tresorerie_compte_soldes");
    }

    ouvrirCompte(compte) {
        if (!compte.compte_id) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "tresorerie.compte",
            res_id: compte.compte_id,
            views: [[false, "form"]],
        });
    }

    ouvrirSaisies() {
        this.action.doAction("plan_tresorerie.action_tresorerie_saisie", {
            additionalContext: { search_default_a_valider: 1 },
        });
    }

    ouvrirAction(xmlid) {
        this.action.doAction(xmlid);
    }

    ouvrirArbitrage() {
        this.action.doAction("plan_tresorerie.action_tresorerie_arbitrage");
    }

    ouvrirPlanSociete(ligne) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: MODELE_PLAN,
            res_id: ligne.plan_id,
            views: [[false, "form"]],
        });
    }

    // ------------------------------------------------------------------
    // Actions du RAF : note, synthese, exports
    // ------------------------------------------------------------------
    /** Appel serveur avec verrou d'interface, puis rechargement. */
    async executer(methode, args = [], message = null) {
        if (this.state.occupe) {
            return;
        }
        this.state.occupe = true;
        try {
            const resultat = await this.orm.call(MODELE_PLAN, methode, [[this.plan.id], ...args]);
            await this.charger();
            if (message) {
                this.notification.add(message, { type: "success" });
            }
            return resultat;
        } finally {
            this.state.occupe = false;
        }
    }

    modifierNote() {
        this.state.noteTexte = this.d.note.texte || "";
        this.state.noteEdition = true;
    }

    async enregistrerNote() {
        await this.executer("action_enregistrer_note", [this.state.noteTexte], _t("Note enregistree."));
        this.state.noteEdition = false;
    }

    redigerSynthese() {
        return this.executer("action_rediger_synthese", [], _t("Synthese redigee."));
    }

    envoyerSynthese() {
        return this.executer("action_envoyer_synthese", [], _t("Synthese envoyee a la direction."));
    }

    async exporterExcel() {
        const action = await this.orm.call(MODELE_PLAN, "action_exporter_xlsx", [[this.plan.id]]);
        this.action.doAction(action);
    }

    async imprimer() {
        const action = await this.orm.call(MODELE_PLAN, "action_imprimer", [[this.plan.id]]);
        this.action.doAction(action);
    }
}

registry.category("actions").add("plan_tresorerie.tableau_bord", TableauBordTresorerie);
