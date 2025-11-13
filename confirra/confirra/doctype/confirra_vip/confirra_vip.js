frappe.ui.form.on('Confirra VIP', {
  refresh(frm) {
    // Lock the form after first save: allow only server-controlled updates
    if (!frm.is_new()) {
      frm.set_read_only();
      // Still allow opening existing link via button
      frm.disable_save();
    }
    // Show Stripe payment link if present
    if (frm.doc.stripe_payment_link) {
      frm.dashboard.add_indicator(__('Payment link ready'), 'green');
      frm.add_custom_button(__('Open Payment Link'), () => {
        window.open(frm.doc.stripe_payment_link, '_blank');
      }, __('Stripe'));

      // Show success modal once per session
      if (!frm._vip_modal_shown) {
        frm._vip_modal_shown = true;
        frappe.msgprint({
          title: __('Payment Link Ready'),
          message: __(
            'Your VIP payment link is ready. <br><br><a href="{0}" target="_blank" class="btn btn-primary">Open Payment Link</a>'
          ).replace('{0}', frm.doc.stripe_payment_link),
          indicator: 'green'
        });
      }
    }

    // Hint if email missing
    if (!frm.doc.email) {
      frm.dashboard.add_indicator(__('Email required to generate link'), 'orange');
    }

    // Generate payment link if missing; auto-save if new
    if (!frm.doc.stripe_payment_link && frm.doc.email) {
      frm.add_custom_button(__('Generate Stripe Payment Link'), async () => {
        try {
          // Auto-save if the document is new so it has a name
          if (frm.is_new()) {
            await frm.save();
          }
          frappe.show_alert({message: __('Generating…'), indicator: 'blue'});
          const r = await frappe.call({
            method: 'confirra.confirra.doctype.confirra_vip.confirra_vip.create_vip_payment',
            args: { doc: frm.doc.name }
          });
          const url = r.message;
          if (url) {
            await frm.reload_doc();
            frappe.msgprint({
              title: __('Payment Link Generated'),
              message: __(
                'Your VIP payment link is generated. <br><br><a href="{0}" target="_blank" class="btn btn-primary">Open Payment Link</a>'
              ).replace('{0}', url),
              indicator: 'green'
            });
          }
        } catch (err) {
          const msg = err?.message || err?.exception || (err?.xhr && err.xhr.responseText) || String(err);
          frappe.msgprint({ title: __('Payment Link Error'), message: msg, indicator: 'red' });
        }
      }, __('Stripe'));
    }
  }
});