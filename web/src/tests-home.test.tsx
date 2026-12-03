import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { StudentTests } from './tests-home';

const props = { firstName: 'Aziza', onFocus: () => {}, renderAttempt: () => null };

it('starts with three explicit sections, with Rash unavailable until its workflow is defined', () => {
  const html = renderToStaticMarkup(<StudentTests {...props} initialHandle={null} />);
  expect(html).toContain('Test bo‘limlari');
  expect(html).toContain('Mavzulashtirilgan testlar');
  expect(html).toContain('MS yangi testlar');
  expect(html).toContain('Bot tekshiruvi (Rash)');
  expect(html).toMatch(/<button[^>]*disabled=""[^>]*>.*?Bot tekshiruvi \(Rash\).*?Tez orada/s);
  expect(html.match(/class="practice-entry test-section-entry"/g)).toHaveLength(3);
  expect(html).toContain('Xabarlarni to‘xtatish');
  expect(html).toContain('Aziza, Basiratga xush kelibsiz!');
  expect(html).not.toContain('type="search"');
  expect(html).not.toContain('Testlar ro‘yxati');
});

it('shared test links bypass the section chooser and open the selected test', () => {
  const html = renderToStaticMarkup(<StudentTests {...props} initialHandle={'a'.repeat(32)} />);
  expect(html).toContain('Testlarga qaytish');
  expect(html).not.toContain('Test bo‘limlari');
  expect(html).not.toContain('Bot tekshiruvi (Rash)');
});
