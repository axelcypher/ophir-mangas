// Logic of the views that needs no browser and is not in unit.test.mjs: release dates given only
// as a year, volume numbers as people type them, gaps in runs, and amounts on their way into a
// form field and back.
import assert from 'node:assert/strict';
import { describe, test } from 'node:test';
import { loadScripts } from './scripts.mjs';

const { run } = loadScripts(['js/core.js', 'js/mangas-ui.js', 'js/views.js', 'js/dashboard.js']);
run(`state.boot={user:{id:1},settings:{},conditions:{},statuses:{ordered:'Bestellt',delivered:'Angekommen'},watchlists:[]}`);
const js = JSON.stringify;
const labels = rows => run(`preorderGroups(${js(rows)}).map(group=>group.label)`);
const order = (expected_release, status = 'ordered') => ({ id: 1, status, expected_release });
const year = new Date().getUTCFullYear();

describe('releases in the preorder list', () => {
  test('last year is overdue, next year is not', () => {
    assert.deepEqual(labels([order(`${year - 1}-12`)]), ['Überfällig']);
    assert.deepEqual(labels([order(`${year - 1}`)]), ['Überfällig']);
    assert.deepEqual(labels([order(`${year + 1}`)]), [`${year + 1}`]);
  });

  test('"some time this year" is not overdue', { todo: 'BUG OM-15: „2026“ steht im Vergleich vor „2026-01“ und gilt damit als überfällig' }, () => {
    assert.notDeepEqual(labels([order(`${year}`)]), ['Überfällig']);
  });
});

describe('volume numbers', () => {
  const parsed = text => run(`parseNumbers(${js(text)})`);

  test('ranges either way round, any separator, half numbers with comma or point', () => {
    assert.deepEqual(parsed('3-1, 5'), [1, 2, 3, 5]);
    assert.deepEqual(parsed('1–3;5 7'), [1, 2, 3, 5, 7]);
    assert.deepEqual(parsed('2.5, 1, 1, 2'), [1, 2, 2.5]);
    assert.deepEqual(parsed(''), []);
  });

  test('anything else is refused as a whole, and so is a slip like 1-9999', () => {
    for (const text of ['1-3, x', 'Band 3', '1-', '-3', '1--3', '1-9999', '12345']) assert.equal(parsed(text), null, text);
    assert.equal(parsed('1-501').length, 501);
    assert.equal(parsed('1-502'), null);
  });

  test('shown short, they are read back as the same numbers', () => {
    for (const numbers of [[], [1], [1, 2, 3, 5, 7, 8], [1, 2, 2.5, 3], [0.5, 10, 11]]) {
      assert.deepEqual(parsed(run(`compactNumbers(${js(numbers)})`)), numbers, js(numbers));
    }
  });
});

describe('gaps', () => {
  const rows = gaps => run(`gapRows(${js(gaps)})`).map(row => row.gap ? row.gap.number_label : row.run ? [row.from, row.to] : row.label);
  const gap = (number_label, volume = null) => ({ number_label, volume });

  test('only numbers in a row that the catalogue lacks are created at once', () => {
    assert.deepEqual(rows([gap('3'), gap('4'), gap('5', { id: 5 }), gap('6'), gap('8'), gap('9')]), [[3, 4], '5', [6, 6], [8, 9]]);
    assert.deepEqual(rows([gap('1'), gap('1.5'), gap('2')]), [[1, 1], '1.5', [2, 2]]);
  });
});

describe('amounts in form fields', () => {
  test('are written with a comma and full cents, so that they are read back as they were', () => {
    const written = amount => run(`amountValue(${js(amount)})`);
    assert.deepEqual([0, 5, 7.5, 0.05, 1299.95, 19800].map(written), ['0', '5', '7,50', '0,05', '1299,95', '19800']);
    assert.deepEqual([null, ''].map(written), ['', ''], 'no amount is not zero');
  });
});
