# -*- coding: utf-8 -*-
from odoo import _, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def action_bulk_reset_to_draft(self):
        """Repasse en brouillon en lot les écritures sélectionnées.

        Pour chaque écriture du recordset :
        - Si elle est déjà en brouillon, on l'ignore.
        - Si elle n'est pas comptabilisée (annulée, etc.), on l'ignore
          avec un libellé d'état.
        - Sinon on appelle l'action standard `button_draft` d'Odoo.
          Toute erreur est attrapée par écriture, sans casser le lot.

        On affiche en fin de traitement une notification résumant le
        nombre d'écritures traitées, ignorées et bloquées."""

        if not self:
            return self._bulk_reset_notification(
                ok_count=0, already_draft_count=0, errors=[])

        # On désactive le tracking pour accélérer (chaque button_draft
        # peut générer des messages mail sinon, ce qui ralentit
        # fortement sur de gros lots).
        ctx_no_track = dict(self.env.context, tracking_disable=True)

        ok = self.env['account.move']
        already_draft = self.env['account.move']
        errors = []  # liste de tuples (move, raison)

        for move in self:
            if move.state == 'draft':
                already_draft |= move
                continue
            if move.state != 'posted':
                errors.append((
                    move,
                    _("État non-comptabilisé : %s") % move.state,
                ))
                continue
            try:
                move.with_context(ctx_no_track).button_draft()
                ok |= move
            except Exception as exc:
                # On retient juste la première ligne du message pour
                # garder le compte rendu lisible.
                reason = str(exc).split('\n', 1)[0]
                errors.append((move, reason))

        return self._bulk_reset_notification(
            ok_count=len(ok),
            already_draft_count=len(already_draft),
            errors=errors,
        )

    def _bulk_reset_notification(self, ok_count, already_draft_count, errors):
        """Construit la notification de fin de traitement."""
        parts = []
        if ok_count:
            parts.append(
                _("%d écriture(s) repassée(s) en brouillon.") % ok_count)
        if already_draft_count:
            parts.append(
                _("%d déjà en brouillon, ignorée(s).") % already_draft_count)
        if errors:
            parts.append(
                _("%d écriture(s) non éligible(s) :") % len(errors))
            for move, reason in errors[:10]:
                ref = move.name or move.ref or ("id=%s" % move.id)
                parts.append("  - %s : %s" % (ref, reason[:100]))
            if len(errors) > 10:
                parts.append(_("  … et %d autre(s).") % (len(errors) - 10))

        if not parts:
            parts.append(_("Aucune écriture à traiter."))

        notif_type = 'success' if ok_count and not errors else (
            'warning' if errors else 'info')

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Remise en brouillon en lot"),
                'message': '\n'.join(parts),
                'type': notif_type,
                'sticky': bool(errors),
            },
        }
