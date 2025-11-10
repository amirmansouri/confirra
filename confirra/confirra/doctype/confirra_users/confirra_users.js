frappe.ui.form.on('Confirra Users', {
  onload_post_render(frm) {
    setup_grid_hooks(frm);
  },
  refresh(frm) {
    setup_grid_hooks(frm);
    const isAgency_ownerType = frm.doc.type === 'agency_owner';
    frm.toggle_display('number_store', isAgency_ownerType);
    frm.toggle_display('stores', isAgency_ownerType);
    frm.toggle_display('store_agency_name', !isAgency_ownerType);
    frm.toggle_reqd('store_agency_name', !isAgency_ownerType);

    update_store_add_state(frm);
    enforce_store_row_limit(frm);
  },
  type(frm) {
    const isAgency_ownerType = frm.doc.type === 'agency_owner';
    frm.toggle_display('number_store', isAgency_ownerType);
    frm.toggle_display('stores', isAgency_ownerType);
    frm.toggle_display('store_agency_name', !isAgency_ownerType);
    frm.toggle_reqd('store_agency_name', !isAgency_ownerType);
    update_store_add_state(frm);
    enforce_store_row_limit(frm);
  },
  number_store(frm) {
    update_store_add_state(frm);
    enforce_store_row_limit(frm);
  },
  stores_add(frm) {
    update_store_add_state(frm);
    enforce_store_row_limit(frm);
  },
  stores_remove(frm) {
    update_store_add_state(frm);
  }
});

function setup_grid_hooks(frm) {
  const field = frm.get_field('stores');
  if (!field || !field.grid) return;

  // Guard against double installation
  if (field.grid._confirra_limit_hook_installed) return;
  field.grid._confirra_limit_hook_installed = true;

  // Re-hide/show add button after any grid rerender
  $(frm.wrapper).off('grid-row-render.confirra-stores');
  $(frm.wrapper).on('grid-row-render.confirra-stores', () => {
    update_store_add_state(frm);
  });

  // Block add via button clicks when at/over limit
  $(frm.wrapper).off('click.confirra-stores-add', '.grid-add-row');
  $(frm.wrapper).on('click.confirra-stores-add', '.grid-add-row', (e) => {
    const limit = get_limit(frm);
    const rows = (frm.doc.stores || []).length;
    if (rows >= limit) {
      e.preventDefault();
      e.stopImmediatePropagation();
      frappe.msgprint(`You can add only ${limit} stores.`);
      update_store_add_state(frm);
      return false;
    }
  });

  // Block add via keyboard duplication/append by wrapping grid.add_new_row
  const originalAdd = field.grid.add_new_row.bind(field.grid);
  field.grid.add_new_row = function (...args) {
    const limit = get_limit(frm);
    const rows = (frm.doc.stores || []).length;
    if (rows >= limit) {
      frappe.msgprint(`You can add only ${limit} stores.`);
      update_store_add_state(frm);
      return;
    }
    return originalAdd(...args);
  };
}

function get_limit(frm) {
  const raw = frm.doc.number_store;
  const limit = parseInt(raw != null ? raw : 0, 10);
  return isNaN(limit) ? 0 : limit;
}

function update_store_add_state(frm) {
  const limit = get_limit(frm);
  const rows = (frm.doc.stores || []).length;
  const can_add = rows < limit;

  const field = frm.get_field('stores');
  if (!field || !field.grid) return;

  // Update flags so core toolbar logic can work
  field.df.cannot_add_rows = !can_add;
  field.grid.df.cannot_add_rows = !can_add;
  field.grid.cannot_add_rows = !can_add;

  try {
    // Recompute toolbar to properly add/remove the 'hidden' class
    field.grid.setup_toolbar();

    const $wrap = field.grid.wrapper;
    const $addRow = $wrap.find('.grid-add-row');
    const $addMulti = $wrap.find('.grid-add-multiple-rows');

    if (can_add) {
      $addRow.removeClass('hidden').prop('disabled', false).show();
      $addMulti.removeClass('hidden').prop('disabled', false).show();
    } else {
      $addRow.addClass('hidden').prop('disabled', true).hide();
      $addMulti.addClass('hidden').prop('disabled', true).hide();
    }

    // Handle append control inside the open row form
    $wrap.find('.grid-append-row')[can_add ? 'show' : 'hide']().prop('disabled', !can_add);
  } catch (e) {
    // no-op
  }
}

function enforce_store_row_limit(frm) {
  const limit = get_limit(frm);
  if (!limit || limit < 0) return;

  const field = frm.get_field('stores');
  if (!field || !field.grid) return;

  const rows = (frm.doc.stores || []).length;
  if (rows > limit) {
    const to_remove = rows - limit;
    for (let i = 0; i < to_remove; i++) {
      const last = frm.doc.stores[frm.doc.stores.length - 1];
      const idx = last && last.idx ? last.idx - 1 : frm.doc.stores.length - 1;
      field.grid.remove(idx);
    }
    frm.refresh_field('stores');
    update_store_add_state(frm);
    frappe.msgprint(`You can add only ${limit} stores.`);
  }
}