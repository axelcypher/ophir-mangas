// The dialogs that write: what is saved is what was meant, an untouched dialog changes nothing,
// "Rückgängig" brings back what was there, and texts from the shared catalogue stay texts.
// Known faults are marked { todo: 'BUG OM-…' }: they fail today, and the mark goes with the fault.
import assert from 'node:assert/strict';
import { after, before, beforeEach, describe, test } from 'node:test';
import { chromePath, startBrowser, startServer } from './harness.mjs';

// The small catalogue of tests/conftest.py: editions, and volumes by edition and number.
const AOT_DE = 1, AOT_JA = 2, FRIEREN_DE = 3, SPY_DE = 4, FRIEREN_EN = 5;
const AOT_1 = 1, AOT_3 = 3, AOT_JA_1 = 7, FRIEREN_1 = 8, FRIEREN_2 = 9, SPY_1 = 12, SPY_2 = 13;
const skip = !chromePath() && !process.env.CI ? 'Chrome not found' : false;
const js = JSON.stringify;

describe('dialogs in the browser', { skip }, () => {
  let server, page;

  before(async () => {
    server = await startServer();
    page = await startBrowser();
    await page.login(server.base, 'demo', 'mangas-1234');
  });
  after(async () => { await page?.close(); server?.stop(); });
  beforeEach(async () => {
    page.problems.splice(0);
    await page.evaluate(`(()=>{while(document.querySelector('.dl-modal-overlay'))closeDialog();document.querySelectorAll('.overlay:not(.hidden)').forEach(overlay=>closeOverlay(overlay.id));document.querySelectorAll('.toast').forEach(toast=>toast.remove());return 1})()`);
  });

  const shown = selector => page.waitFor(`Boolean(document.querySelector(${js(selector)}))`, { message: selector });
  const gone = selector => page.waitFor(`!document.querySelector(${js(selector)})`, { message: `${selector} to close` });
  const click = async selector => { await shown(selector); await page.evaluate(`(document.querySelector(${js(selector)}).click(),1)`); };
  const twice = async selector => { await shown(selector); await page.evaluate(`(()=>{const button=document.querySelector(${js(selector)});button.click();button.click();return 1})()`); };
  const fill = (selector, value) => page.evaluate(`(()=>{const field=document.querySelector(${js(selector)});field.value=${js(value)};field.dispatchEvent(new Event('input'));field.dispatchEvent(new Event('change'));return 1})()`);
  const answer = yes => page.evaluate(`(window.asked=[],window.confirm=question=>{asked.push(question);return ${yes}},1)`);
  const toasted = pattern => page.waitFor(`[...document.querySelectorAll('.toast')].some(toast=>${pattern}.test(toast.innerText))`, { message: `the message ${pattern}` });
  // Straight to the server, as the app itself asks: path, and for a write the method and the body.
  const api = (path, method, body) => page.evaluate(`api(${js(path)}${method ? `,{method:${js(method)}${body ? `,body:${js(js(body))}` : ''}}` : ''})`);
  const volume = id => api(`/api/volumes/${id}`);
  const edition = id => api(`/api/editions/${id}`);
  const copies = async id => (await volume(id)).entries;
  async function openVolume(id, tab = 'copies') {
    await page.evaluate(`openVolume(${id},${js(tab)}).then(()=>1)`);
    await page.waitFor(`state.modalVolume?.id===${id}&&!document.querySelector('#volume-modal').classList.contains('hidden')`, { message: 'the volume to open' });
  }
  async function openEdition(id) {
    await page.evaluate(`openEdition(${id}).then(()=>1)`);
    await page.waitFor(`state.modalEdition?.id===${id}&&!document.querySelector('#edition-modal').classList.contains('hidden')`, { message: 'the edition to open' });
  }
  const undo = async () => {
    await page.waitFor(`[...document.querySelectorAll('.toast button')].some(button=>button.innerText==='Rückgängig')`, { message: 'the offer to undo' });
    await page.evaluate(`([...document.querySelectorAll('.toast button')].find(button=>button.innerText==='Rückgängig').click(),1)`);
  };
  // A series with one edition and its volumes, for tests that change or delete what they use.
  async function newEdition(title, numbers = [1], fields = {}) {
    const series = await api('/api/series', 'POST', { title });
    const created = await api('/api/editions', 'POST', { series_id: series.id, publisher: 'Carlsen', language: 'de', list_price: 7.5, currency: 'EUR', ...fields });
    for (const number of numbers) await api('/api/volumes', 'POST', { edition_id: created.id, number });
    return { series: series.id, edition: created.id, volumes: (await edition(created.id)).volumes.map(item => item.id) };
  }

  test('saving an untouched dialog changes nothing', async () => {
    await api(`/api/volumes/${AOT_JA_1}`, 'PATCH', { title: 'Der Fall, Teil 1', variant: 'Limited "Gold" Edition', isbn: '9784063842760', release_date: '2010-03', list_price: 1429,
      currency: 'JPY', pages: 194, source_url: 'https://shop.example.test/aot?a=1&b=2', description: 'Zeile 1\nZeile 2 mit "Zitat" & <Klammern>' });
    await api(`/api/editions/${AOT_JA}`, 'PATCH', { title: 'Shingeki & Co. "Deluxe"', label: 'Perfect <Edition>', volume_count: 34, status: 'completed', list_price: 1299.95, description: 'Zwei\nZeilen' });
    await api(`/api/series/${(await edition(AOT_JA)).series_id}`, 'PATCH', { original_volumes: 34, start_year: 2009, description: 'Mauern, Titanen\nund ein Keller' });
    await api('/api/collection', 'POST', { volume_id: AOT_JA_1, quantity: 2, condition: 'reading_marks', purchase_price: '1.299,95', purchased_at: '2024-02-29', shop: 'Laden "Süd"',
      location: 'Regal 2', extras: 'Schuber, Postkarte', first_printing: true, notes: 'Knick; hinten\nSchuber fehlt' });
    await api('/api/preorders', 'POST', { volume_id: AOT_JA_1, shop: "Mike's", order_number: 'A-1', ordered_at: '2025-11-30', price: '250,5', shipping: 15, paid: 100,
      quantity: 2, expected_release: '2099-10', tracking: 'DE 1', notes: 'Anzahlung\nüberwiesen' });
    const withoutStamps = value => JSON.parse(js(value, (key, inner) => key === 'updated_at' ? undefined : inner));
    const everything = async () => withoutStamps([await volume(AOT_JA_1), await edition(AOT_JA), await api(`/api/series/${(await edition(AOT_JA)).series_id}`)]);
    const before = await everything();

    await openVolume(AOT_JA_1);
    await click('[data-edit-entry]');
    await shown('#entry-save');
    assert.equal(await page.evaluate(`document.querySelector('#entry-dialog [data-field="purchase_price"]').value`), '1299,95');
    await click('#entry-save');
    await gone('#entry-dialog');

    await openVolume(AOT_JA_1, 'preorders');
    await click('[data-edit-preorder]');
    await click('#preorder-save');
    await gone('#preorder-dialog');

    await click('[data-volume-action="edit"]');
    await click('#volume-form [data-save]');
    await gone('#volume-form');

    await page.evaluate(`(closeOverlay('volume-modal'),1)`);
    await openEdition(AOT_JA);
    await click('[data-edition-action="edit"]');
    await click('#edition-form [data-save]');
    await gone('#edition-form');

    await click('[data-edition-action="series"]');
    await click('#series-edit');
    await click('#series-form [data-save]');
    await gone('#series-form');

    assert.deepEqual(await everything(), before);
    assert.deepEqual(page.problems.splice(0), []);
  });

  // An empty price means "not known", and what somebody paid is in euros.
  test('no price is made up from the list price', async () => {
    const offered = async (button, field) => {
      await click(button);
      await shown(field);
      const value = await page.evaluate(`document.querySelector(${js(field)}).value`);
      await page.evaluate('(closeDialog(),1)');
      return value;
    };
    for (const [currency, price] of [['EUR', '7,50'], ['JPY', '']]) {
      const made = await newEdition(`Regal in ${currency}`, [1], { currency });
      await openVolume(made.volumes[0]);
      assert.equal(await offered('[data-volume-action="copy"]', '#entry-dialog [data-field="purchase_price"]'), price);
      assert.equal(await offered('[data-volume-action="preorder"]', '#preorder-dialog [data-field="price"]'), price);
      await page.evaluate(`(closeOverlay('volume-modal'),1)`);
      await openEdition(made.edition);
      assert.equal(await offered('[data-edition-action="own"]', '#own-range [data-field="purchase_price"]'), price);
      await page.evaluate(`(closeOverlay('edition-modal'),1)`);

      await api('/api/collection', 'POST', { volume_id: made.volumes[0], notes: 'Geschenk' });
      await openVolume(made.volumes[0]);
      await click('[data-edit-entry]');
      await click('#entry-save');
      await gone('#entry-dialog');
      assert.deepEqual((await copies(made.volumes[0])).map(copy => [copy.purchase_price, copy.notes]), [[null, 'Geschenk']]);
      await page.evaluate(`(closeOverlay('volume-modal'),1)`);
    }
    assert.deepEqual(page.problems.splice(0), []);
  });

  test('a removed copy comes back as it was', async () => {
    await api('/api/collection', 'POST', { volume_id: FRIEREN_1, quantity: 3, condition: 'very_good', purchase_price: '45,50', purchased_at: '2025-03', shop: 'Comicladen', location: 'Regal 1',
      extras: 'Postkarte', first_printing: true, notes: 'Geschenk' });
    const fields = ({ quantity, condition, purchase_price, purchased_at, shop, location, extras, first_printing, notes }) =>
      ({ quantity, condition, purchase_price, purchased_at, shop, location, extras, first_printing, notes });
    const [before] = await copies(FRIEREN_1);
    await openVolume(FRIEREN_1);
    await click('[data-delete-entry]');
    await page.waitFor(`state.modalVolume?.entries?.length===0`, { message: 'the copy to go' });
    assert.deepEqual(await copies(FRIEREN_1), []);
    await undo();
    await page.waitFor(`state.modalVolume?.entries?.length===1`, { message: 'the copy to come back' });
    assert.deepEqual((await copies(FRIEREN_1)).map(fields), [fields(before)]);
    assert.deepEqual(page.problems.splice(0), []);
  });

  test('a removed copy that comes back still belongs to its preorder', { todo: 'BUG OM-22: „Rückgängig“ verwirft die Verbindung zur Vorbestellung, deren nächste Korrektur erreicht das Exemplar nicht mehr' }, async () => {
    const order = await api('/api/preorders', 'POST', { volume_id: FRIEREN_2, price: 9, status: 'delivered' });
    await openVolume(FRIEREN_2);
    await click('[data-delete-entry]');
    await page.waitFor(`state.modalVolume?.entries?.length===0`, { message: 'the copy to go' });
    await undo();
    await page.waitFor(`state.modalVolume?.entries?.length===1`, { message: 'the copy to come back' });
    // A correction of the order reaches the copy it booked, and does not book a second one.
    await api(`/api/preorders/${order.id}`, 'PATCH', { price: 11 });
    assert.deepEqual((await copies(FRIEREN_2)).map(copy => copy.purchase_price), [11]);
  });

  describe('wishlists', () => {
    const lists = () => page.evaluate(`state.boot.watchlists`);
    let second;

    before(async () => {
      second = (await api('/api/watchlists', 'POST', { name: 'Später' })).id;
      await page.evaluate(`refreshCounts().then(()=>1)`);
    });

    test('every list keeps its own target price and note', async () => {
      const own = (await lists()).find(list => list.id !== second);
      await api(`/api/watchlists/${own.id}/volumes`, 'POST', { volume_id: SPY_1, target_price: 5, note: 'nur Erstauflage' });
      await api(`/api/watchlists/${second}/volumes`, 'POST', { volume_id: SPY_1, target_price: 2, note: 'gebraucht' });
      const wishes = async () => Object.fromEntries((await volume(SPY_1)).lists.map(list => [list.list_id, [list.target_price, list.note]]));
      const before = await wishes();
      await page.evaluate(`(openWishDialog('volumes',${SPY_1}),1)`);
      await click('#wish-save');
      await gone('#wish-dialog');
      assert.deepEqual(await wishes(), before);
      // A changed field goes to both lists, the other field stays each list's own.
      await page.evaluate(`(openWishDialog('volumes',${SPY_1}),1)`);
      await shown('#wish-save');
      await fill('#wish-dialog [data-field="target_price"]', '4');
      await click('#wish-save');
      await gone('#wish-dialog');
      assert.deepEqual(await wishes(), { [own.id]: [4, 'nur Erstauflage'], [second]: [4, 'gebraucht'] });
    });

    test('a wish that is refused leaves no empty list behind', { todo: 'BUG OM-23: die neue Liste ist angelegt, bevor der Zielpreis geprüft ist' }, async () => {
      const names = () => page.evaluate(`api('/api/watchlists').then(answer=>(answer.lists||answer).map(list=>list.name))`);
      const before = await names();
      await page.evaluate(`(openWishDialog('volumes',${SPY_2}),1)`);
      await shown('#wish-save');
      await fill('#wish-new-list', 'Gebraucht suchen');
      await fill('#wish-dialog [data-field="target_price"]', 'ca. 5');
      await click('#wish-save');
      await page.waitFor(`document.querySelector('.toast')`, { message: 'the message' });
      assert.deepEqual(await names(), before);
    });

    test('the heart of an edition on a second list takes it off that list', { todo: 'BUG OM-25: das Herz fragt immer die Standardliste' }, async () => {
      await api(`/api/watchlists/${second}/editions`, 'POST', { edition_id: FRIEREN_EN, note: 'ab Band 1' });
      await page.evaluate(`refreshCounts().then(()=>1)`);
      await page.route('watchlist', second);
      await click(`[data-wish-edition="${FRIEREN_EN}"].active`);
      await page.waitFor(`document.querySelector('.toast')`, { message: 'the answer' });
      assert.deepEqual((await edition(FRIEREN_EN)).lists, []);
    });

    test('a wish taken back by mistake keeps its target price and note', async () => {
      const own = (await lists()).find(list => list.is_default);
      await api(`/api/watchlists/${own.id}/volumes`, 'POST', { volume_id: AOT_3, target_price: 4.5, note: 'gebraucht' });
      await page.evaluate(`refreshCounts().then(()=>1)`);
      await page.evaluate(`(toggleVolumeWish(${AOT_3},{classList:{contains:()=>true}}),1)`);
      await undo();
      await page.waitFor(`api('/api/volumes/${AOT_3}').then(volume=>volume.lists.length===1)`, { message: 'the wish to come back' });
      const [{ target_price, note }] = (await volume(AOT_3)).lists;
      assert.deepEqual([target_price, note], [4.5, 'gebraucht']);
    });
  });

  describe('a whole shelf at once', () => {
    const own = async (id, numbers, fields = {}) => {
      await openEdition(id);
      await click('[data-edition-action="own"]');
      await shown('#own-range-save');
      await fill('#own-range [data-field="numbers"]', numbers);
      for (const [key, value] of Object.entries(fields)) await fill(`#own-range [data-field="${key}"]`, value);
    };
    const shelf = async id => (await edition(id)).volumes.map(({ number, variant, owned }) => [number, variant, owned]);

    test('creates what the catalogue lacks and adds one copy of each, no second one', async () => {
      const made = await newEdition('Regal auf einmal', [1, 2]);
      await api('/api/collection', 'POST', { volume_id: made.volumes[0] });
      await own(made.edition, '1-3, 5; 2.5', { shop: 'Flohmarkt', purchase_price: '3,50', location: 'Kiste 1' });
      await click('#own-range-save');
      await gone('#own-range');
      assert.deepEqual(await shelf(made.edition), [[1, '', 1], [2, '', 1], [2.5, '', 1], [3, '', 1], [5, '', 1]]);
      const [copy] = await copies((await edition(made.edition)).volumes.find(item => item.number === 5).id);
      assert.deepEqual([copy.shop, copy.purchase_price, copy.location, copy.quantity], ['Flohmarkt', 3.5, 'Kiste 1', 1]);
      assert.deepEqual(page.problems.splice(0), []);
    });

    test('says so when a number cannot be read, and saves nothing', async () => {
      const made = await newEdition('Unleserliche Nummern', [1]);
      for (const numbers of ['', 'eins bis drei', '1-3, x', '1-900']) {
        await own(made.edition, numbers);
        await click('#own-range-save');
        await toasted(/Bandnummern angeben/);
        await page.evaluate(`(closeDialog(),document.querySelectorAll('.toast').forEach(toast=>toast.remove()),1)`);
      }
      assert.deepEqual(await shelf(made.edition), [[1, '', 0]]);
    });

    test('a special edition is not taken for the plain volume', async () => {
      const made = await newEdition('Sonderausgabe im Regal', [1]);
      await api('/api/volumes', 'POST', { edition_id: made.edition, number: 2, variant: 'Limited Edition' });
      await own(made.edition, '1-2');
      await click('#own-range-save');
      await gone('#own-range');
      const volumes = await shelf(made.edition);
      assert.deepEqual([volumes[0], volumes.at(-1)], [[1, '', 1], [2, 'Limited Edition', 0]]);
    });

    test('a volume the catalogue has only as a special edition is added too', { todo: 'BUG OM-44: „Die hast du alle schon“, obwohl weder Band noch Exemplar angelegt wird' }, async () => {
      const made = await newEdition('Nur als Sonderausgabe', [1]);
      await api('/api/volumes', 'POST', { edition_id: made.edition, number: 2, variant: 'Limited Edition' });
      await own(made.edition, '2');
      await click('#own-range-save');
      await gone('#own-range');
      assert.deepEqual(await shelf(made.edition), [[1, '', 0], [2, '', 1], [2, 'Limited Edition', 0]]);
    });

    test('"read up to" reads those volumes and unreads the ones after', async () => {
      const made = await newEdition('Bis hierher gelesen', [1, 2, 3, 4]);
      const read = async () => (await edition(made.edition)).volumes.filter(item => item.read).map(item => item.number);
      const through = async value => {
        await openEdition(made.edition);
        await click('[data-edition-action="read"]');
        await shown('#read-through-save');
        await fill('#read-through [data-field="through"]', value);
        await click('#read-through-save');
        await gone('#read-through');
      };
      await through('3');
      assert.deepEqual(await read(), [1, 2, 3]);
      await through('1');
      assert.deepEqual(await read(), [1]);
      await through('0');
      assert.deepEqual(await read(), []);
      assert.deepEqual(page.problems.splice(0), []);
    });
  });

  test('a restore is previewed, adds or replaces as chosen and can be taken back', async () => {
    const made = await newEdition('Aus der Sicherung', [1]);
    await api('/api/collection', 'POST', { volume_id: made.volumes[0], purchase_price: 8, location: 'Regal' });
    const sorted = rows => rows.map(row => js(row)).sort();
    const collection = async () => sorted(await page.evaluate(`api('/api/export.json').then(backup=>backup.collection.map(({quantity,purchase_price,location,notes})=>({quantity,purchase_price,location,notes})))`));
    const before = await collection();
    const whole = await api('/api/export.json');
    const [{ volume_ref }] = whole.collection.filter(entry => entry.location === 'Regal');
    const backup = { ...whole, collection: [{ volume_ref, quantity: 2, condition: 'new', purchase_price: 75, location: 'Kiste' }], preorders: [], watchlists: [], reading: [], collecting: [] };
    const restored = js({ quantity: 2, purchase_price: 75, location: 'Kiste', notes: '' });
    const choose = content => page.evaluate(`(()=>{const files=new DataTransfer();files.items.add(new File([${js(content)}],'sicherung.json',{type:'application/json'}));
      const input=document.querySelector('#import-json-file');input.files=files.files;input.dispatchEvent(new Event('change'));return 1})()`);
    await page.evaluate(`(openImportExport('import'),1)`);
    assert.equal(await page.evaluate(`document.querySelector('#apply-import').disabled`), true, 'nothing chosen yet');
    await choose('{"collection": [');
    await page.waitFor(`/Keine gültige JSON-Datei/.test(document.querySelector('#import-preview').innerText)`, { message: 'half a file to be refused' });
    assert.equal(await page.evaluate(`document.querySelector('#apply-import').disabled`), true);

    for (const [strategy, after] of [[null, [...before, restored].sort()], ['replace', [restored]]]) {
      await page.evaluate(`(openImportExport('import'),1)`);
      await choose(js(backup));
      await page.waitFor(`!document.querySelector('#apply-import').disabled`, { message: 'the preview' });
      assert.match(await page.evaluate(`document.querySelector('#import-preview').innerText`), /1 Sammlungseintrag/);
      assert.deepEqual(await collection(), before, 'a preview changes nothing');
      if (strategy) await page.evaluate(`(document.querySelector('input[name="strategy"][value="${strategy}"]').checked=true,1)`);
      await click('#apply-import');
      await page.waitFor(`document.querySelector('#import-modal').classList.contains('hidden')`, { message: 'the restore' });
      assert.deepEqual(await collection(), after, strategy || 'nothing is replaced unless asked for');
      await undo();
      await toasted(/rückgängig gemacht/);
      assert.deepEqual(await collection(), before);
      await page.evaluate(`(document.querySelectorAll('.toast').forEach(toast=>toast.remove()),1)`);
    }
    assert.deepEqual(page.problems.splice(0), []);
  });

  describe('deleting', () => {
    test('asks first, and a booked copy outlives its preorder', async () => {
      const [id] = (await newEdition('Zum Löschen')).volumes;
      await api('/api/preorders', 'POST', { volume_id: id, price: 9, status: 'delivered' });
      const remove = async () => { await openVolume(id, 'preorders'); await click('[data-edit-preorder]'); await click('#preorder-delete'); };
      await answer(false);
      await remove();
      assert.match(await page.evaluate(`asked.join()`), /bleiben in der Sammlung/);
      assert.equal((await volume(id)).preorders.length, 1);
      await page.evaluate(`(closeDialog(),1)`);
      await answer(true);
      await remove();
      await gone('#preorder-dialog');
      const { entries, preorders } = await volume(id);
      assert.deepEqual([entries.length, entries[0].preorder_id, preorders.length], [1, null, 0]);
      assert.deepEqual(page.problems.splice(0), []);
    });

    test('a volume, an edition and a series leave the catalogue only after a yes', async () => {
      const made = await newEdition('Doppelt angelegt', [1, 2]);
      const known = path => page.evaluate(`api(${js(path)}).then(()=>true,error=>{if(error.status===404)return false;throw error})`);
      const steps = [
        [`/api/volumes/${made.volumes[1]}`, () => openVolume(made.volumes[1], 'info'), '#volume-delete', /Doppelt angelegt · Band 2.*endgültig/],
        [`/api/editions/${made.edition}`, () => openEdition(made.edition), '[data-edition-action="delete"]', /Doppelt angelegt.*mit allen Bänden endgültig/],
        [`/api/series/${made.series}`, async () => { await page.evaluate(`(openSeriesDialog(${made.series}),1)`); }, '#series-delete', /Doppelt angelegt.*mit allen Ausgaben und Bänden endgültig/],
      ];
      for (const [path, open, button, question] of steps) {
        await open();
        await answer(false);
        await click(button);
        assert.match(await page.evaluate(`asked.join()`), question);
        assert.equal(await known(path), true, `${path} after a no`);
        await answer(true);
        await click(button);
        await page.waitFor(`api(${js(path)}).then(()=>false,error=>error.status===404)`, { message: `${path} to go` });
        await toasted(/gelöscht/);
        await page.evaluate(`(()=>{while(document.querySelector('.dl-modal-overlay'))closeDialog();document.querySelectorAll('.overlay:not(.hidden)').forEach(overlay=>closeOverlay(overlay.id));document.querySelectorAll('.toast').forEach(toast=>toast.remove());return 1})()`);
      }
    });

    test('what somebody owns, reads or wishes cannot be deleted from its dialog', async () => {
      const made = await newEdition('In Gebrauch', [1, 2]);
      await api('/api/collection', 'POST', { volume_id: made.volumes[0] });
      await openVolume(made.volumes[0], 'info');
      assert.equal(await page.evaluate(`Boolean(document.querySelector('#volume-delete'))`), false);
      await openVolume(made.volumes[1], 'info');
      assert.equal(await page.evaluate(`Boolean(document.querySelector('#volume-delete'))`), true);
      await page.evaluate(`(closeOverlay('volume-modal'),1)`);
      await openEdition(made.edition);
      assert.equal(await page.evaluate(`Boolean(document.querySelector('[data-edition-action="delete"]'))`), false);
    });
  });

  test('a volume that is in the catalogue already is only entered again on purpose', async () => {
    const made = await newEdition('Zweimal derselbe Band', [1]);
    await openEdition(made.edition);
    await click('[data-edition-action="new-volume"]');
    await shown('#volume-form [data-save]');
    assert.equal(await page.evaluate(`document.querySelector('#volume-form [data-field="number"]').value`), '2', 'the next number is filled in');
    await fill('#volume-form [data-field="number"]', '1');
    await fill('#volume-after', 'open');
    await click('#volume-form [data-save]');
    await shown('#volume-form [data-force]');
    assert.match(await page.evaluate(`document.querySelector('#volume-note').innerText`), /Schon im Katalog\?/);
    const numbers = async () => (await edition(made.edition)).volumes.map(item => item.number);
    assert.deepEqual(await numbers(), [1]);
    await click('#volume-form [data-force]');
    await gone('#volume-form');
    assert.deepEqual(await numbers(), [1, 1]);
    assert.deepEqual(page.problems.splice(0), []);
  });

  test('a price in a currency the form does not know keeps it', { todo: 'BUG OM-20: gespeichert wird EUR mit demselben Betrag' }, async () => {
    const [id] = (await newEdition('Aus Schweden')).volumes;
    await api(`/api/volumes/${id}`, 'PATCH', { list_price: 89, currency: 'SEK' });
    await openVolume(id);
    await click('[data-volume-action="edit"]');
    await shown('#volume-form [data-save]');
    await fill('#volume-form [data-field="description"]', 'Nur die Beschreibung geändert');
    await click('#volume-form [data-save]');
    await gone('#volume-form');
    const { list_price, currency, description } = await volume(id);
    assert.deepEqual([list_price, currency, description], [89, 'SEK', 'Nur die Beschreibung geändert']);
  });

  test('an unfinished source link does not lock the info tab', async () => {
    const [id] = (await newEdition('Halber Link')).volumes;
    await openVolume(id, 'copies');
    await page.evaluate(`(state.modalVolume.source_url='https://',1)`);   // as the catalogue may have it
    await click('[data-volume-tab="info"]');
    assert.ok(await page.evaluate(`Boolean(document.querySelector('#volume-tab-body .fig-facts'))`));
    assert.deepEqual(page.problems.splice(0), []);
  });

  test('a second click on the save button adds nothing twice', { todo: 'BUG OM-24: „Hinzufügen“ und „Vorbestellung anlegen“ werden beim Speichern nicht gesperrt' }, async () => {
    const [id] = (await newEdition('Doppelklick')).volumes;
    await openVolume(id);
    await click('[data-volume-action="copy"]');
    await twice('#entry-save');
    await gone('#entry-dialog');
    await click('[data-volume-action="preorder"]');
    await twice('#preorder-save');
    await gone('#preorder-dialog');
    const { entries, preorders } = await volume(id);
    assert.deepEqual([entries.length, preorders.length], [1, 1]);
  });

  test('a second click does not add a whole shelf twice', { todo: 'BUG OM-24: auch „Welche Bände besitzt du?“ bleibt beim Speichern bedienbar' }, async () => {
    const made = await newEdition('Regal doppelt', [1, 2, 3]);
    await openEdition(made.edition);
    await click('[data-edition-action="own"]');
    await shown('#own-range-save');
    await fill('#own-range [data-field="numbers"]', '1-3');
    await twice('#own-range-save');
    await gone('#own-range');
    assert.deepEqual((await edition(made.edition)).volumes.map(item => item.owned), [1, 1, 1]);
  });

  describe('gaps and releases', () => {
    test('a gap is filled in by one click, and numbers the catalogue lacks are created', async () => {
      const made = await newEdition('Mit Lücken', [1, 2, 6]);
      await api(`/api/editions/${made.edition}/collecting`, 'PUT', {});
      await api('/api/collection', 'POST', { volume_id: made.volumes[0] });
      await page.route('gaps');
      await click(`[data-gap-run="${made.edition}:3:5"]`);
      await page.waitFor(`api('/api/editions/${made.edition}').then(edition=>edition.volumes.length===6)`, { message: 'the volumes 3 to 5' });
      await page.waitFor(`!document.querySelector('[data-gap-run="${made.edition}:3:5"]')`, { message: 'the gaps to be drawn again' });
      await click(`[data-gap-own="${made.volumes[1]}"]`);
      await page.waitFor(`api('/api/editions/${made.edition}').then(edition=>edition.volumes.filter(volume=>volume.owned).length===2)`, { message: 'the copy of volume 2' });
      const { volumes, gaps } = await edition(made.edition);
      assert.deepEqual(volumes.map(item => [item.number, item.owned]), [[1, 1], [2, 1], [3, 0], [4, 0], [5, 0], [6, 0]]);
      assert.deepEqual(gaps, ['3', '4', '5', '6']);
      assert.deepEqual(page.problems.splice(0), []);
    });

    test('a coming volume is preordered from the calendar with its date and price', async () => {
      const month = new Date(Date.UTC(new Date().getUTCFullYear(), new Date().getUTCMonth() + 2, 15)).toISOString().slice(0, 10);
      const made = await newEdition('Kommt bald', [1, 2]);
      await api(`/api/volumes/${made.volumes[1]}`, 'PATCH', { release_date: month, list_price: 8 });
      await api(`/api/editions/${made.edition}/collecting`, 'PUT', {});
      await page.route('calendar');
      await click(`[data-calendar-preorder="${made.volumes[1]}"]`);
      await click('#preorder-save');
      await gone('#preorder-dialog');
      const [order] = (await volume(made.volumes[1])).preorders;
      assert.deepEqual([order.expected_release, order.price, order.quantity, order.status], [month, 8, 1, 'ordered']);
      await page.waitFor(`!document.querySelector('[data-calendar-preorder="${made.volumes[1]}"]')`, { message: 'the row to show the preorder' });
      assert.deepEqual(page.problems.splice(0), []);
    });
  });

  describe('texts from other accounts', () => {
    const evil = field => `"><img src=x onerror="window.pwned='${field}'"><b data-injected="${field}">${field}</b>`;
    const named = fields => Object.fromEntries(fields.map(field => [field, evil(field)]));
    const link = 'https://example.test/"><b data-injected="link">';
    const clean = async where => assert.deepEqual(await page.evaluate(`[window.pwned??null,[...document.querySelectorAll('[data-injected]')].map(element=>element.dataset.injected)]`), [null, []], where);
    let made, list;

    before(async () => {
      const series = await api('/api/series', 'POST', { ...named(['title', 'original_title', 'alt_titles', 'authors', 'genres', 'description']), source_url: link });
      const created = await api('/api/editions', 'POST', { series_id: series.id, ...named(['title', 'publisher', 'label', 'format', 'description']), language: 'de', source_url: link, collect: true });
      const add = fields => api('/api/volumes', 'POST', { edition_id: created.id, ...fields });
      const first = await add({ number: 1, ...named(['title', 'variant', 'description']), attributes: { '<b data-injected="key">Maße</b>': evil('value') }, source_url: link, release_date: '2020-01-02' });
      const second = await add({ number: 2, title: evil('gap'), release_date: '2020-02-03' });
      const coming = await add({ number: 3, title: evil('coming'), release_date: new Date(Date.now() + 40 * 86400000).toISOString().slice(0, 10) });
      const special = await add({ title: evil('special'), release_date: '2021-01-01' });
      made = { series: series.id, edition: created.id, first: first.id, second: second.id, coming: coming.id, special: special.id };
      await api('/api/collection', 'POST', { volume_id: made.first, ...named(['shop', 'location', 'extras', 'notes']) });
      await api('/api/preorders', 'POST', { volume_id: made.first, ...named(['shop', 'order_number', 'tracking', 'notes']) });
      await api(`/api/volumes/${made.first}/prices`, 'POST', { amount: 5, note: evil('price note') });
      await api(`/api/volumes/${made.first}/read`, 'PUT', {});
      list = (await api('/api/watchlists', 'POST', { name: evil('list') })).id;
      await api(`/api/watchlists/${list}/volumes`, 'POST', { volume_id: made.coming, note: evil('wish note') });
      await api(`/api/watchlists/${list}/editions`, 'POST', { edition_id: made.edition, note: evil('edition note') });
      await page.evaluate(`refreshCounts().then(()=>1)`);
    });

    test('stay texts in every view', async () => {
      for (const route of ['dashboard', 'catalog', 'collection', 'reading', 'gaps', 'calendar', 'preorders']) {
        await page.route(route);
        assert.match(await page.evaluate(`document.querySelector('#content').innerText`), /<b data-injected=/, `${route} shows the entry`);
        await clean(route);
      }
      await page.route('watchlist', list);
      assert.match(await page.evaluate(`document.querySelector('#content').innerText`), /<b data-injected=/);
      await clean('watchlist');
    });

    test('stay texts in every kind of group', async () => {
      for (const route of ['catalog', 'collection', 'watchlist']) {
        for (const kind of ['series', 'publisher', 'author', 'genre', 'volumes', '']) {
          await page.route(route, route === 'watchlist' ? list : undefined);
          await click(`[data-group-by="${kind}"]`);
          await page.waitFor(`state.grouping[${js({ catalog: 'catalog', collection: 'collection', watchlist: 'watch' }[route])}].by===${js(kind)}&&document.querySelector(${js(kind && kind !== 'volumes' ? '.fig-group-tile' : '.fig-tile')})`, { message: `${route} by ${kind}` });
          await clean(`${route} by ${kind}`);
        }
      }
      assert.deepEqual(page.problems.splice(0), []);
    });

    test('stay texts in every tab and dialog', async () => {
      for (const tab of ['copies', 'preorders', 'value', 'lists', 'info']) {
        await openVolume(made.first, tab);
        await clean(tab);
      }
      assert.match(await page.evaluate(`document.querySelector('#volume-tab-body').textContent`), /<b data-injected="key">Maße/, 'the info tab shows what a shop page brought along');
      await openEdition(made.edition);
      await clean('edition');
      for (const dialog of [`openEntryDialog(state.modalVolume,state.modalVolume.entries[0])`, `openPreorderDialog(state.modalVolume,state.modalVolume.preorders[0])`,
        `openWishDialog('volumes',${made.first})`, `openWishDialog('editions',${made.edition})`, `openImageDialog('volumes',state.modalVolume)`, `openOwnRange(state.modalEdition)`,
        `openReadThrough(state.modalEdition)`, `openSeriesDialog(${made.series})`, `api('/api/series/${made.series}').then(series=>openSeriesForm(series,{seriesId:series.id}))`,
        `openEditionForm(state.modalEdition,{editionId:${made.edition},series:state.modalEdition.series})`, `openVolumeForm(state.modalVolume,{volumeId:${made.first},edition:state.modalVolume.edition})`,
        `chooseEdition(${made.series})`]) {
        await page.evaluate(`(${dialog},1)`);
        await shown('.dl-modal-overlay .dl-modal-actions');
        await clean(dialog);
        await page.evaluate(`(()=>{while(document.querySelector('.dl-modal-overlay'))closeDialog();return 1})()`);
      }
      assert.deepEqual(page.problems.splice(0), []);
    });

    test('stay texts when something is searched and picked', async () => {
      await click('#global-search-open');
      await fill('#global-search-input', 'injected');
      await page.waitFor(`/<b data-injected=/.test(document.querySelector('#search-results').innerText)`, { message: 'the quick search' });
      await clean('quick search');
      await page.evaluate(`(document.querySelectorAll('.overlay:not(.hidden)').forEach(overlay=>closeOverlay(overlay.id)),openNewManga({title:'injected'}),1)`);
      await page.waitFor(`/<b data-injected=/.test(document.querySelector('#new-series-results').innerText)`, { message: 'the series to pick' });
      await clean('new manga');
      await page.evaluate(`(closeDialog(),pickVolume('Wählen',()=>{}),1)`);
      await fill('#pick-query', 'injected');
      await page.waitFor(`/<b data-injected=/.test(document.querySelector('#pick-results').innerText)`, { message: 'the volume to pick' });
      await clean('pick a volume');
    });

    test('stay texts when they come from a shop page', async () => {
      const result = { sources: ['page'], warnings: [evil('warning')], covers: [link, 'https://example.test/2.jpg'], series: named(['title', 'original_title', 'authors']),
        edition: named(['publisher', 'format']), volume: { number: '7', ...named(['title', 'description']) }, match: { edition_id: made.edition } };
      for (const match of [{ edition_id: made.edition }, { series_id: made.series }, {}]) {
        await page.evaluate(`(handleProposal(${js({ ...result, match })}),1)`);
        await shown('.dl-modal-overlay .dl-modal-actions');
        await clean(js(match));
        await page.evaluate(`(()=>{while(document.querySelector('.dl-modal-overlay'))closeDialog();return 1})()`);
      }
    });

    // Last, it leaves the app.
    test('stay texts on the public profile', async () => {
      await api('/api/account/public-profile', 'PUT', { enabled: true, slug: 'alex', show_wishlist: true, show_reading: true });
      await page.goto(`${server.base}/u/alex`);
      await page.waitFor(`/<b data-injected=/.test(document.body.innerText)`, { message: 'the edition on the public profile' });
      await clean('public profile');
    });
  });
});
