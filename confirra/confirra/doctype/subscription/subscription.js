frappe.ui.form.on('Subscription', {
  async refresh(frm) {
    const { text, color } = getLocalizedStatusLabel(frm.doc);
    try {
      frm.dashboard.clear_headline();
    } catch (e) {
      // ignore
    }
    frm.dashboard.add_indicator(text, color);

    // Add a secondary indicator if cancellation is scheduled
    if (cint(frm.doc.cancel_scheduled)) {
      const langRaw = (frappe.boot && (frappe.boot.lang || (frappe.boot.sysdefaults && frappe.boot.sysdefaults.language))) || 'en';
      const lang = String(langRaw).toLowerCase();
      const when = frm.doc.end_date;
      let note = '';
      if (when) {
        const date = new Date(`${when}T00:00:00`);
        if (lang.startsWith('fr')) {
          const dateStr = date.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' });
          note = `Annulation prévue ${dateStr}`;
        } else {
          // Build English date without comma (e.g., "Nov 7 2026")
          const month = date.toLocaleString('en-US', { month: 'short' });
          const day = date.getDate();
          const year = date.getFullYear();
          const dateStr = `${month} ${day} ${year}`;
          note = `Cancel scheduled ${dateStr}`;
        }
      } else {
        note = lang.startsWith('fr') ? 'Annulation prévue' : 'Cancel scheduled';
      }
      frm.dashboard.add_indicator(note, 'gray');
    }

    // Show Subscription Schedule status when available (skip "not_started")
    if (frm.doc.stripe_schedule_status) {
      const s = String(frm.doc.stripe_schedule_status).toLowerCase();
      // Do not show a badge when the schedule is not started
      if (s !== 'not_started') {
        const color = s === 'active' ? 'blue' : s === 'completed' ? 'green' : s === 'canceled' ? 'red' : 'gray';
        const labelMapFr = { active: 'Planning actif', completed: 'Planning terminé', canceled: 'Planning annulé', released: 'Planning relâché' };
        const labelMapEn = { active: 'Schedule active', completed: 'Schedule completed', canceled: 'Schedule canceled', released: 'Schedule released' };
        const langRaw = (frappe.boot && (frappe.boot.lang || (frappe.boot.sysdefaults && frappe.boot.sysdefaults.language))) || 'en';
        const lang = String(langRaw).toLowerCase();
        const label = (lang.startsWith('fr') ? labelMapFr[s] : labelMapEn[s]) || (`Schedule: ${s}`);
        frm.dashboard.add_indicator(label, color);
      }
    }

    // Add action buttons to explicitly control Stripe
    if (!frm.is_new()) {
      const isDisabled = !!cint(frm.doc.disabled);
      const status = String(frm.doc.stripe_status || '').toLowerCase();

      // Manual Sync button to reflect Stripe-side changes
      frm.add_custom_button(__('Sync with Stripe'), async () => {
        try {
          frappe.show_alert({message: __('Syncing…'), indicator: 'blue'});
          await frappe.call({
            method: 'confirra.confirra.doctype.subscription.subscription.sync_stripe_subscription',
            args: { subscription_name: frm.doc.name }
          });
          await frm.reload_doc();
          frappe.show_alert({message: __('Synced from Stripe'), indicator: 'green'});
        } catch (err) {
          frappe.msgprint({ title: __('Error'), message: err.message || String(err) });
        }
      });

      // Auto-calculate price on open using current Billing Interval
      try {
        const priceList = frm.doc.billing_interval || 'Monthly';
        const r = await frappe.call({
          method: 'confirra.confirra.doctype.subscription.subscription.compute_subscription_items',
          args: { subscription_name: frm.doc.name, price_list: priceList }
        });
        const summary = (r.message && r.message.summary) || {};
        await frm.set_value('price', summary.total || 0);
      } catch (err) {}

      // Resume only when currently disabled or cancel is scheduled
      frm.add_custom_button(__('Resume (enable) in Stripe'), async () => {
        try {
          frappe.show_alert({message: __('Resuming…'), indicator: 'blue'});
          const r = await frappe.call({
            method: 'confirra.confirra.doctype.subscription.subscription.stripe_resume',
            args: { subscription_name: frm.doc.name }
          });
          frappe.show_alert({message: __('Stripe subscription resumed'), indicator: 'green'});
          await frm.reload_doc();
        } catch (err) {
          frappe.msgprint({
            title: __('Error'),
            message: err.message || String(err)
          });
        }
      });

      // Disable only when currently active (not canceled)
      frm.add_custom_button(__('Disable (schedule cancel) in Stripe'), async () => {
        try {
          frappe.show_alert({message: __('Disabling…'), indicator: 'blue'});
          const r = await frappe.call({
            method: 'confirra.confirra.doctype.subscription.subscription.stripe_disable',
            args: { subscription_name: frm.doc.name, immediate: 0 }
          });
          frappe.show_alert({message: __('Stripe cancellation scheduled'), indicator: 'orange'});
          await frm.reload_doc();
        } catch (err) {
          frappe.msgprint({
            title: __('Error'),
            message: err.message || String(err)
          });
        }
      });

      // Disable buttons conditionally
      const $btns = frm.page.btn_group.find('.btn-group .btn');
      $btns.each(function() {
        const t = (this.innerText || '').toLowerCase();
        if (t.includes('resume')) {
          // Only allow Resume when subscription is disabled, cancel is scheduled, or already canceled in Stripe
          if (!(isDisabled || cint(frm.doc.cancel_scheduled) || status === 'canceled')) {
            this.disabled = true;
            this.classList.add('btn-default');
          }
        } else if (t.includes('disable')) {
          // Disable the Disable button when already canceled, cancel is scheduled, or record is disabled locally
          if (status === 'canceled' || cint(frm.doc.cancel_scheduled) || isDisabled) {
            this.disabled = true;
            this.classList.add('btn-default');
          }
        }
      });

      // Filter Plan options by compatibility when a user is selected
      if (frm.doc.users) {
        frappe.call({
          method: 'confirra.confirra.doctype.subscription.subscription.get_compatible_plans',
          args: { subscription_name: frm.doc.name }
        }).then(r => {
          const names = (r.message || []).map(String);
          frm.set_query('plan', () => ({ filters: { name: ['in', names.length ? names : ['__none__']] } }));
        }).catch(() => {});
      }
    }
  }
});

// Auto-recalculate when key fields change
frappe.ui.form.on('Subscription', {
  users: async function(frm) {
    const priceList = frm.doc.billing_interval || 'Monthly';
    try {
      if (!frm.doc.users || !frm.doc.plan) return;
      // Preview price without requiring save
      const r = await frappe.call({
        method: 'confirra.confirra.doctype.subscription.subscription.compute_subscription_price_preview',
        args: { users: frm.doc.users, plan: frm.doc.plan, price_list: priceList }
      });
      const total = (r.message && r.message.total) || 0;
      await frm.set_value('price', total);
    } catch (e) {}
  },
  plan: async function(frm) {
    const priceList = frm.doc.billing_interval || 'Monthly';
    try {
      if (!frm.doc.users || !frm.doc.plan) return;
      const r = await frappe.call({
        method: 'confirra.confirra.doctype.subscription.subscription.compute_subscription_price_preview',
        args: { users: frm.doc.users, plan: frm.doc.plan, price_list: priceList }
      });
      const total = (r.message && r.message.total) || 0;
      await frm.set_value('price', total);
    } catch (e) {}
  },
  billing_interval: async function(frm) {
    const priceList = frm.doc.billing_interval || 'Monthly';
    try {
      if (!frm.doc.users || !frm.doc.plan) return;
      const r = await frappe.call({
        method: 'confirra.confirra.doctype.subscription.subscription.compute_subscription_price_preview',
        args: { users: frm.doc.users, plan: frm.doc.plan, price_list: priceList }
      });
      const total = (r.message && r.message.total) || 0;
      await frm.set_value('price', total);
    } catch (e) {}
  }
});

function getLocalizedStatusLabel(doc) {
  const status = (doc.stripe_status || '').toLowerCase();
  const langRaw = (frappe.boot && (frappe.boot.lang || (frappe.boot.sysdefaults && frappe.boot.sysdefaults.language))) || 'en';
  const lang = String(langRaw).toLowerCase();

  const labelFr = {
    trialing: 'Essai',
    active: 'Actif',
    incomplete: 'Incomplet',
    incomplete_expired: 'Expiré sans paiement',
    past_due: 'En retard',
    canceled: 'Annulé',
    unpaid: 'Impayé'
  };
  const labelEn = {
    trialing: 'Trial',
    active: 'Active',
    incomplete: 'Incomplete',
    incomplete_expired: 'Incomplete Expired',
    past_due: 'Past Due',
    canceled: 'Canceled',
    unpaid: 'Unpaid'
  };
  const colorMap = {
    trialing: 'blue',
    active: 'green',
    incomplete: 'gray',
    incomplete_expired: 'gray',
    past_due: 'orange',
    canceled: 'red',
    unpaid: 'red'
  };

  let color = colorMap[status] || 'gray';
  let text = (lang.startsWith('fr') ? labelFr[status] : labelEn[status]) || (status || '').replace('_', ' ').trim();

  if (status === 'trialing') {
    const when = doc.trial_end_date || doc.end_date;
    if (when) {
      // Format localized date
      const date = new Date(`${when}T00:00:00`);
      if (lang.startsWith('fr')) {
        const dateStr = date.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' });
        text = `Essai ${dateStr}`; // e.g., Essai 4 nov. 2026
      } else {
        const dateStr = date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
        text = `Trial ${dateStr}`; // e.g., Trial Nov 4, 2026
      }
    }
  }

  return { text, color };
}