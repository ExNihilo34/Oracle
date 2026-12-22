// Unit tests for oracle/web/assets/ui/livestate.js: what Settings → Tools says about live
// information and where the user is (Oracle 3.4), and the icons and words of the live steps.
//   node --test tests/web/*.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  liveSupported, LOCATION_MODES, UNIT_CHOICES, MAX_PLACE, POLL_MS, MAX_POLLS, T, cleanPlace, locationView,
  unitsLine, stillLooking, linkedHome, modeText, inUse,
} from '../../oracle/web/assets/ui/livestate.js';
import { summaryText, summaryParts, stepIcon, FAILED_PHRASE, FAILED_PHRASES } from '../../oracle/web/assets/ui/steps.js';
import { icon } from '../../oracle/web/assets/icons.js';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const FOUND = { enabled: true, mode: 'auto', place: 'Chicago, Illinois, United States', ok: true, looking: false,
  message: 'Found from this computer’s internet connection. It is approximate.', at: '2026-12-20T22:30:00+00:00',
  unitsNow: '°F and miles' };

test('liveSupported: only a PC that lists "live"', () => {
  assert.equal(liveSupported({ features: ['tools', 'live'] }), true);
  assert.equal(liveSupported({ features: ['tools', 'ownTools'] }), false);
  assert.equal(liveSupported({ features: 'live' }), false);
  assert.equal(liveSupported({}), false);
  assert.equal(liveSupported(null), false);
});

test('the choices are the ones the PC accepts (oracle/config.py)', () => {
  const config = read('oracle/config.py');
  const choices = (key) => JSON.parse(`[${config.match(new RegExp(`"${key}": \\(([^)]*)\\)`))[1]}]`);
  assert.deepEqual(LOCATION_MODES.map((m) => m.value), choices('location'));
  assert.deepEqual(UNIT_CHOICES.map((u) => u.value), choices('units'));
  assert.equal(MAX_PLACE, Number(config.match(/MAX_LOCATION_PLACE = (\d+)/)[1]));
  for (const mode of LOCATION_MODES) assert.ok(T.modeDesc[mode.value], mode.value);
  assert.ok(Object.isFrozen(LOCATION_MODES) && Object.isFrozen(UNIT_CHOICES) && Object.isFrozen(T));
});

test('modeText: the PC is told what it can do, another device what the PC does', () => {
  for (const mode of LOCATION_MODES) {
    assert.equal(modeText(mode.value), T.modeDesc[mode.value]);
    assert.equal(modeText(mode.value, false), T.modeDescAway[mode.value]);
  }
  assert.equal(modeText('elsewhere'), T.modeDesc.auto);
  assert.equal(modeText(undefined, false), T.modeDescAway.auto);
  // Nothing can be typed or chosen on another device, so its words never say so...
  for (const text of Object.values(T.modeDescAway)) assert.doesNotMatch(text, /\btype\b|\bhere\b|your internet connection/i);
  // ... and they say what a phone that travels needs to know: the place is the PC's.
  for (const mode of ['auto', 'manual']) {
    assert.match(T.modeDescAway[mode], /one location for every device/);
    assert.match(T.modeDescAway[mode], /say where in your message/);
  }
  assert.match(T.modeDescAway.off, /doesn’t use a location/);
});

test('inUse: the PC goes by its own settings, another device by what the PC says it uses', () => {
  const mine = { liveInfo: true, location: 'manual' };
  // The PC's page: its settings, which change there before the PC has answered.
  assert.deepEqual(inUse(null, mine), { on: true, mode: 'manual' });
  assert.deepEqual(inUse({ enabled: false, mode: 'off' }, mine), { on: true, mode: 'manual' });
  assert.deepEqual(inUse(FOUND, { liveInfo: false, location: 'off' }), { on: false, mode: 'off' });
  assert.deepEqual(inUse(null, { liveInfo: 'yes', location: 'elsewhere' }), { on: false, mode: 'auto' });
  assert.deepEqual(inUse(null, null), { on: false, mode: 'auto' });
  // Another device: its copy of the settings may be older than the PC's answer.
  assert.deepEqual(inUse(FOUND, { liveInfo: false, location: 'off' }, false), { on: true, mode: 'auto' });
  assert.deepEqual(inUse({ enabled: true, mode: 'manual' }, { liveInfo: true, location: 'auto' }, false), { on: true, mode: 'manual' });
  assert.deepEqual(inUse({ enabled: true, mode: 'off' }, mine, false), { on: true, mode: 'off' });
  // Switched off on the PC: the PC then calls the mode "off" too; the page keeps its own for when it is on again.
  assert.deepEqual(inUse({ enabled: false, mode: 'off' }, mine, false), { on: false, mode: 'manual' });
  // Until the PC has answered, or when its answer is no answer: the device's own copy.
  assert.deepEqual(inUse(null, mine, false), { on: true, mode: 'manual' });
  assert.deepEqual(inUse('nothing', mine, false), { on: true, mode: 'manual' });
  assert.deepEqual(inUse({ enabled: true, mode: 'sideways' }, mine, false), { on: true, mode: 'manual' });
  assert.deepEqual(inUse({ enabled: 'yes' }, mine, false), { on: false, mode: 'manual' });
});

test('cleanPlace: one line with single spaces, as the PC stores it', () => {
  assert.equal(cleanPlace('  10 Rue de Rivoli,\n  Paris \t France '), '10 Rue de Rivoli, Paris France');
  assert.equal(cleanPlace('60601'), '60601');
  assert.equal(cleanPlace(''), '');
  assert.equal(cleanPlace('   '), '');
  assert.equal(cleanPlace(undefined), '');
  assert.equal(cleanPlace(60601), '');
  assert.equal(cleanPlace('x'.repeat(MAX_PLACE)), 'x'.repeat(MAX_PLACE));
  assert.equal(cleanPlace('x'.repeat(MAX_PLACE + 1)), null);
  assert.equal(cleanPlace(` ${'x'.repeat(MAX_PLACE)} `), 'x'.repeat(MAX_PLACE)); // (the spaces around don't count)
});

test('locationView: a place in use is shown with how Oracle knows it', () => {
  assert.deepEqual(locationView(FOUND), {
    text: 'Chicago, Illinois, United States · Found from this computer’s internet connection. It is approximate.',
    dot: 'ok' });
  assert.deepEqual(locationView({ ...FOUND, mode: 'manual', place: 'Paris, France', message: 'Set by you.' }),
    { text: 'Paris, France · Set by you.', dot: 'ok' });
  assert.deepEqual(locationView({ ...FOUND, message: '' }), { text: 'Chicago, Illinois, United States', dot: 'ok' });
});

test('locationView: looking, not found, off', () => {
  const none = { enabled: true, mode: 'auto', place: '', ok: false };
  assert.deepEqual(locationView({ ...none, looking: true, message: 'Oracle hasn’t looked yet.' }),
    { text: 'Finding where you are…', dot: 'pulse' });
  assert.deepEqual(locationView({ ...none, looking: false, message: 'Oracle couldn’t find out where this computer is. You can type your place instead.' }),
    { text: 'Oracle couldn’t find out where this computer is. You can type your place instead.', dot: 'warn' });
  assert.deepEqual(locationView({ ...none, mode: 'manual', message: 'Type a city, an address or a postal code.' }),
    { text: 'Type a city, an address or a postal code.', dot: 'warn' });
  assert.deepEqual(locationView({ ...none, looking: false, message: '' }), { text: 'Finding where you are…', dot: 'warn' });
  // A place that is not used (the clock disagrees with the connection): the sentence, and a warning dot.
  assert.equal(locationView({ ...none, place: '', message: 'This computer’s internet connection points to Chicago, but its clock is set to another time zone.' }).dot, 'warn');
  assert.deepEqual(locationView({ ...FOUND, mode: 'off', message: 'Oracle doesn’t use a location.' }),
    { text: 'Oracle doesn’t use a location.', dot: '' });
  assert.deepEqual(locationView({ enabled: true, mode: 'off' }), { text: T.modeDesc.off, dot: '' });
  assert.deepEqual(locationView({ ...FOUND, enabled: false }), { text: 'Live information is off.', dot: '' });
});

test('locationView: an answer that is no answer, and words that are not text', () => {
  for (const odd of [null, undefined, 'x', 5, []]) {
    assert.deepEqual(locationView(odd), { text: 'Finding where you are…', dot: 'warn' });
  }
  assert.deepEqual(locationView({ ok: true, place: 5, message: ['x'] }), { text: 'Finding where you are…', dot: 'warn' });
  assert.deepEqual(locationView({ ok: true, place: '  Chicago  ', mode: 'elsewhere' }), { text: 'Chicago', dot: 'ok' });
  assert.deepEqual(locationView({ ok: 'yes', place: 'Chicago', looking: 'yes' }), { text: 'Finding where you are…', dot: 'warn' });
});

test('unitsLine: "Automatic" says what it means right now', () => {
  assert.equal(unitsLine(FOUND, { units: 'auto' }), 'For temperatures and distances. Now: °F and miles.');
  assert.equal(unitsLine(FOUND, {}), 'For temperatures and distances. Now: °F and miles.');
  assert.equal(unitsLine({ unitsNow: '°C and kilometers' }, { units: 'auto' }), 'For temperatures and distances. Now: °C and kilometers.');
  assert.equal(unitsLine(FOUND, { units: 'metric' }), 'For temperatures and distances.');
  assert.equal(unitsLine(FOUND, { units: 'us' }), 'For temperatures and distances.');
  assert.equal(unitsLine(null, { units: 'auto' }), 'For temperatures and distances.');
  assert.equal(unitsLine({ unitsNow: 7 }, null), 'For temperatures and distances.');
});

test('stillLooking: the page asks again while the PC looks, but not forever', () => {
  assert.equal(stillLooking({ looking: true }, 0), true);
  assert.equal(stillLooking({ looking: true }), true);
  assert.equal(stillLooking({ looking: true }, MAX_POLLS - 1), true);
  assert.equal(stillLooking({ looking: true }, MAX_POLLS), false);
  assert.equal(stillLooking({ looking: false }, 0), false);
  assert.equal(stillLooking({ looking: 'true' }, 0), false);
  assert.equal(stillLooking(null, 0), false);
  assert.ok(POLL_MS >= 1000 && POLL_MS * MAX_POLLS <= 60_000, 'at most a minute of asking');
});

test('linkedHome: a machine that shows another machine’s chats says whose settings count', () => {
  assert.equal(linkedHome({ sync: { state: 'linked', name: 'Mac mini' } }), 'Mac mini');
  assert.equal(linkedHome({ sync: { state: 'linked', name: '  ' } }), 'another machine');
  assert.equal(linkedHome({ sync: { state: 'linked' } }), 'another machine');
  assert.equal(linkedHome({ sync: { state: 'off', name: 'Mac mini' } }), '');
  assert.equal(linkedHome({ sync: 'linked' }), '');
  assert.equal(linkedHome({}), '');
  assert.equal(linkedHome(null), '');
  assert.equal(T.linked('Mac mini'), 'The chats shown here are kept on Mac mini, so they use its location and its settings for live information, not these.');
  assert.ok(T.linked('').includes('another machine'));
});

test('the words name the computer Oracle runs on, and every service a lookup can go to', () => {
  assert.ok(T.services('PC').startsWith('Lookups go straight from this PC to free public services, with no account:'));
  assert.ok(T.services('Mac', false).startsWith('Lookups go straight from the Mac running Oracle to'));
  assert.equal(T.pcOnly('Mac'), 'You can change these on the Mac running Oracle.');
  // Every service of oracle/live/net.py is named, by the name people know it under.
  const net = read('oracle/live/net.py');
  const ids = [...net.matchAll(/Service\("([a-z-]+)", "([^"]+)"/g)].map((m) => m[1]);
  assert.ok(ids.length >= 20, 'the list of services was read');
  const named = { 'open-meteo': 'Open-Meteo', nws: 'US National Weather Service', nominatim: 'OpenStreetMap',
    photon: 'Photon', wikipedia: 'Wikipedia', zippopotam: 'Zippopotam', osrm: 'OSRM', 'osrm-demo': 'OSRM',
    ipwho: 'ipwho.is', geojs: 'GeoJS',
    'ipapi-is': 'ipapi.is',
    ifconfig: 'ifconfig.co', ipinfo: 'ipinfo.io', bigdatacloud: 'BigDataCloud', frankfurter: 'Frankfurter',
    'er-api': 'ExchangeRate-API', coinbase: 'Coinbase', coingecko: 'CoinGecko', yahoo: 'Yahoo Finance',
    'yahoo-search': 'Yahoo Finance', espn: 'ESPN', 'bing-news': 'Bing News', 'google-news': 'Google News',
    transitous: 'Transitous', 'google-maps': 'Google Maps' };
  for (const id of ids) {
    assert.ok(named[id], `a new service (${id}) must be named in Settings and in this test`);
    assert.ok(T.services('PC').includes(named[id]), id);
  }
});

test('a live step has an icon of its own that exists', () => {
  const kinds = { weather: 'cloudSun', places: 'pin', route: 'route', clock: 'clock', money: 'banknote',
    scores: 'trophy', news: 'news' };
  for (const [kind, name] of Object.entries(kinds)) {
    assert.equal(stepIcon(kind), name);
    const svg = icon(name, 16);
    assert.ok(svg.includes('<svg') && /<(path|rect|circle)/.test(svg), name);
    assert.notEqual(svg, icon('tool', 16), `${name} is drawn, not the generic tool`);
  }
  // The kinds are the ones the tools give their steps (oracle/tools/live.py).
  const live = read('oracle/tools/live.py');
  const given = new Set([...live.matchAll(/kind="([a-z]+)"\)/g)].map((m) => m[1]));
  assert.deepEqual([...given].sort(), Object.keys(kinds).sort());
});

test('the work row names each kind of live lookup once, as the PC does', () => {
  const step = (tool, status = 'done') => ({ id: `s-${tool}-${status}`, kind: 'weather', tool, status });
  assert.equal(summaryText([step('get_weather'), step('get_weather'), step('get_scores'), step('get_time', 'running'),
    step('convert_currency', 'stopped')], 9000), 'Thought for 9 s · Checked the weather · Checked the scores');
  const all = ['get_scores', 'get_quote', 'convert_currency', 'get_directions', 'get_time', 'get_news', 'find_places',
    'get_weather'].map((tool) => step(tool));
  assert.equal(summaryText(all), 'Checked the weather · Looked for places · Read the news · Checked the time · Got directions · Converted currency · Looked up a price · Checked the scores');
  // The same phrases as oracle/tools/prompt.py, word for word.
  const prompt = read('oracle/tools/prompt.py');
  for (const [, tool, phrase] of read('oracle/web/assets/ui/steps.js').matchAll(/\['((?:get|find|convert)_[a-z_]+)', '([^']+)'\]/g)) {
    assert.ok(prompt.includes(`("${tool}", "${phrase}")`), `${tool}: ${phrase}`);
  }
});

test('a lookup that never worked says so in the row, in the warning colour, as the PC writes it', () => {
  const step = (tool, status = 'error', n = 1) => ({ id: `s-${tool}-${n}`, kind: 'weather', tool, status });
  assert.equal(summaryText([step('get_weather')]), "Couldn't check the weather");
  assert.equal(summaryText([step('get_weather'), step('get_weather', 'refused', 2)], 3000), "Thought for 3 s · Couldn't check the weather");
  // A try that worked is what counts; one that was stopped, or still runs, did not fail.
  assert.equal(summaryText([step('get_weather'), step('get_weather', 'done', 2)]), 'Checked the weather');
  assert.equal(summaryText([step('get_weather', 'stopped')]), '');
  assert.equal(summaryText([step('get_weather', 'running')]), '');
  assert.equal(summaryText([step('get_scores'), step('get_weather', 'done'), step('find_places'), step('get_news', 'done')]),
    "Checked the weather · Couldn't look for places · Read the news · Couldn't check the scores");
  assert.equal(summaryText([step('run_python'), step('set_reminder')]), '');
  // The phrase is marked like the one of a failed web search, wherever the summary comes from.
  assert.deepEqual(summaryParts("Thought for 2 s · Couldn't check the weather · Read the news"), [
    { text: 'Thought for 2 s', failed: false }, { text: "Couldn't check the weather", failed: true },
    { text: 'Read the news', failed: false }]);
  assert.equal(FAILED_PHRASES[0], FAILED_PHRASE);
  assert.ok(Object.isFrozen(FAILED_PHRASES));
  // The same phrases as oracle/tools/prompt.py (_LIVE_FAILED), word for word and in its order.
  const prompt = read('oracle/tools/prompt.py');
  const theirs = [...prompt.matchAll(/\("((?:get|find|convert)_[a-z_]+)", "(Couldn't [^"]+)", "The [a-z]+ lookup"\)/g)].map((m) => [m[1], m[2]]);
  const mine = [...read('oracle/web/assets/ui/steps.js').matchAll(/\['((?:get|find|convert)_[a-z_]+)', "(Couldn't [^"]+)"\]/g)].map((m) => [m[1], m[2]]);
  assert.equal(theirs.length, 8);
  assert.deepEqual(mine, theirs);
  assert.deepEqual(FAILED_PHRASES.slice(1), theirs.map(([, phrase]) => phrase));
});
