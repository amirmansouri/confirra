frappe.ui.form.on('Pricing Rule', {
  setup(frm) {
    ensure_price_list_visible(frm);
  },
  refresh(frm) {
    ensure_price_list_visible(frm);
    toggle_rate_discount_fields(frm);
  },

  onload_post_render(frm) {
    // Run after ERPNext's default toggles
    ensure_price_list_visible(frm);
  },

  rate_or_discount(frm) {
    ensure_price_list_visible(frm);
    toggle_rate_discount_fields(frm);
  },

  apply_on(frm) {
    // Some core toggles run on this; keep Price List visible
    ensure_price_list_visible(frm);
  },

  selling(frm) {
    ensure_price_list_visible(frm);
  },

  buying(frm) {
    ensure_price_list_visible(frm);
  }
});

function ensure_price_list_visible(frm) {
  ['for_price_list', 'price_list'].forEach((field) => {
    if (frm.fields_dict[field]) {
      frm.set_df_property(field, 'hidden', 0);
      frm.toggle_display(field, true);
      frm.refresh_field(field);
    }
  });

  if (frm.fields_dict.for_price_list) {
    frm.set_query('for_price_list', () => ({ filters: { selling: 1 } }));
  }
}

function toggle_rate_discount_fields(frm) {
  const v = frm.doc.rate_or_discount;

  frm.toggle_display('rate', v === 'Rate');
  frm.toggle_reqd('rate', v === 'Rate');

  frm.toggle_display('discount_percentage', v === 'Discount Percentage');
  frm.toggle_reqd('discount_percentage', v === 'Discount Percentage');

  frm.toggle_display('discount_amount', v === 'Discount Amount');
  frm.toggle_reqd('discount_amount', v === 'Discount Amount');

  const rateField = frm.get_field('rate');
  if (v === 'Rate' && rateField && (rateField.df.read_only || rateField.df.hidden)) {
    frappe.show_alert({
      message: __("Rate field is not editable due to permissions or configuration."),
      indicator: 'orange'
    }, 5);
  }
}