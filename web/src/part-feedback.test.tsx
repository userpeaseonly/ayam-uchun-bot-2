import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { PartFeedback, isPartial } from './part-feedback';
import { questionIssues } from './question-review';
import type { Question } from './types';

it('distinguishes half credit from wrong, complete and pending', () => {
  expect(isPartial(.5)).toBe(true);
  for (const credit of [0, 1, null, undefined]) expect(isPartial(credit)).toBe(false);
  const html = renderToStaticMarkup(<PartFeedback parts={[{id:'a',correct:true,feedback:'Suv'}, {id:'b',correct:false,feedback:'Javob yo‘q'}]} />);
  expect(html).toContain('part-correct');
  expect(html).toContain('part-incorrect');
  expect(html).toContain('Suv');
});

it('requires a key or criterion on each part without requiring shared criteria', () => {
  const q: Question = {number:1,kind:'open',text:'Savol',options:[],parts:[{id:'a',prompt:'Birinchi',accepted_answers:['suv']},{id:'b',prompt:'Ikkinchi',rubric:'havo'}],passage_id:null,source_pages:[],media:[],answer:'',rubric:'',accepted_answers:[],points:2.5,reviewed:false,warnings:[]};
  expect(questionIssues(q,[])).toEqual([]);
  q.parts[1].rubric = '';
  expect(questionIssues(q,[]).length).toBeGreaterThan(0);
});
