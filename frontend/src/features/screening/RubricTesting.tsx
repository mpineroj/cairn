import { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, Bot, ChevronDown, Columns2, RotateCw, UserRound } from 'lucide-react';
import { api } from '../../api';
import { Button } from '../../components/ui';
import { answerLabel, current } from '../../types';
import type { ModelCriterionResult, ModelResult, PreviewRun, RubricTest, SavedRun } from '../../types';
import { useTerms } from '../../vocabulary';

function Alignment({ humanDecision, revisedDecision }: { humanDecision?: string | null; revisedDecision?: string | null }) {
  const aligned = !!humanDecision && !!revisedDecision && humanDecision === revisedDecision;
  return <span className="adjustment-alignment">
    <span className={`adjustment-alignment-value${humanDecision && revisedDecision ? aligned ? ' aligned' : ' divergent' : ''}`}>{!humanDecision ? 'No final decision' : !revisedDecision ? 'Awaiting result' : aligned ? 'Aligned' : 'Not aligned'}</span>
    {humanDecision && <span className="adjustment-alignment-human">Final reviewer: {humanDecision}</span>}
  </span>;
}

function CitedStatement({ text, citations }: { text: string; citations: string[] }) {
  if (!citations.length) return <p>{text}</p>;
  return <details className="adjustment-cited-statement">
    <summary><span>{text}</span><ChevronDown size={14} aria-hidden="true" /></summary>
    {citations.map((quote, index) => <blockquote key={index}>{quote}</blockquote>)}
  </details>;
}

function CompareOverall({ label, variant, result, status }: { label: string; variant: 'original' | 'revised'; result: ModelResult | null; status: string }) {
  return <div className={`adjustment-compare-side ${variant}`} aria-label={`${label} LLM judgment`}>
    <span className="adjustment-compare-version model"><Bot size={14} aria-hidden="true" />{label} · LLM judgment</span>
    {result ? <div className="adjustment-compare-decision"><strong>{result.decision ?? 'No decision'}</strong><span>Score {result.score} / 5</span></div>
      : <p className="muted">{status === 'failed' || status === 'interrupted' ? 'Model result unavailable.' : 'Awaiting model result.'}</p>}
  </div>;
}

function CompareCriterion({ label, variant, row }: { label: string; variant: 'original' | 'revised'; row?: ModelCriterionResult }) {
  return <div className={`adjustment-compare-side ${variant}`} aria-label={`${label} criterion result`}>
    <span className="adjustment-compare-version">{label}</span>
    {row ? <><strong className="adjustment-compare-answer">{answerLabel(row.answer)}</strong>
      {row.overview && <p><strong>Summary</strong>{row.overview}</p>}
      <p><strong>Rationale</strong>{row.rationale}</p></> : <p className="muted">No result available.</p>}
  </div>;
}

function CompareResults({ saved, test, item }: { saved: SavedRun; test: RubricTest; item: RubricTest['items'][number] }) {
  const original = saved.results[item.position];
  const human = saved.judgments[item.position];
  const humanDecision = human?.overall_override;
  const alignmentTone = !humanDecision || !item.result?.decision ? 'neutral' : humanDecision === item.result.decision ? 'aligned' : 'divergent';
  return <>
    <div className="adjustment-compare-overview">
      <div className={`adjustment-compare-side human ${alignmentTone}`} aria-label="Final human judgment and alignment with the revised rubric">
        <span className="adjustment-compare-version">Final human judgment</span>
        <strong className="adjustment-compare-human-decision">{humanDecision || 'Not recorded'}</strong>
        <span className="adjustment-compare-human-alignment">{!humanDecision ? 'No final decision' : !item.result?.decision ? 'Awaiting revised result' : alignmentTone === 'aligned' ? 'Aligned with revised rubric' : 'Differs from revised rubric'}</span>
      </div>
      <div className="adjustment-compare-models" aria-label="Original pilot LLM judgment compared with revised rubric LLM judgment">
        <CompareOverall label="Original pilot" variant="original" result={original?.result ?? null} status={original?.status ?? 'pending'} />
        <span className="adjustment-compare-arrow" role="img" aria-label="then"><ArrowRight size={20} aria-hidden="true" /></span>
        <CompareOverall label="Revised rubric" variant="revised" result={item.result} status={item.status} />
      </div>
    </div>
    <div className="adjustment-compare-grid adjustment-compare-rationales">
      <div><strong>Original pilot rationale</strong><p>{original?.result?.rationale || 'No rationale available.'}</p></div>
      <div><strong>Revised rubric rationale</strong><p>{item.result?.rationale || 'No rationale available.'}</p></div>
    </div>
    <div className="adjustment-compare-criteria"><h4>Criterion judgments <span>Open a row to read the reasoning</span></h4>{test.criteria.map(criterion => {
      const originalRow = original?.result?.criteria[criterion.id];
      const revisedRow = item.result?.criteria[criterion.id];
      const finalReviewerAnswer = human?.overrides[criterion.id];
      const reviewerAnswer = finalReviewerAnswer || human?.criterion_judgments[criterion.id];
      const changed = originalRow && revisedRow && originalRow.answer !== revisedRow.answer;
      return <details className="adjustment-compare-criterion" key={criterion.id}>
        <summary><span className="adjustment-compare-criterion-name">{current(criterion).name}</span>
          <span className="adjustment-compare-answers">
            <span className="adjustment-compare-answer-chip reviewer" aria-label={`Final human judgment: ${answerLabel(reviewerAnswer) || 'Not recorded'}`}><UserRound size={13} aria-hidden="true" /><small>Human final</small>{answerLabel(reviewerAnswer) || '—'}</span>
            <span className="adjustment-compare-answer-chip original" aria-label={`Original pilot LLM judgment: ${answerLabel(originalRow?.answer) || 'Not available'}`}><Bot size={13} aria-hidden="true" /><small>Pilot</small>{answerLabel(originalRow?.answer) || '—'}</span>
            <span className="adjustment-compare-answer-arrow" role="img" aria-label="then"><ArrowRight size={16} aria-hidden="true" /></span>
            <span className={`adjustment-compare-answer-chip revised${changed ? ' changed' : ''}`} aria-label={`Revised rubric LLM judgment: ${answerLabel(revisedRow?.answer) || 'Not available'}`}><Bot size={13} aria-hidden="true" /><small>Revised</small>{answerLabel(revisedRow?.answer) || '—'}</span>
          </span>
          <ChevronDown className="adjustment-compare-chevron" size={16} aria-hidden="true" /></summary>
        <div className="adjustment-compare-grid adjustment-compare-reasoning">
          <CompareCriterion label="Original pilot" variant="original" row={originalRow} />
          <CompareCriterion label="Revised rubric" variant="revised" row={revisedRow} />
        </div>
      </details>;
    })}</div>
  </>;
}

export function RubricTesting({ run, saved, onBack, onFinish }: {
  run: PreviewRun; saved?: SavedRun; onBack: () => void; onFinish: () => void;
}) {
  const t = useTerms();
  const [test, setTest] = useState<RubricTest | null>(null);
  const [loading, setLoading] = useState(!!saved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [comparedIds, setComparedIds] = useState<string[]>([]);
  function toggleCompare(id: string) {
    setComparedIds(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id]);
  }
  useEffect(() => {
    if (!saved) return;
    let cancelled = false;
    api.rubricTest(saved).then(({ test }) => { if (!cancelled) { setTest(test); setError(''); } })
      .catch(err => { if (!cancelled) setError((err as Error).message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [saved?.id, saved?.adjustment?.version]);
  const waiting = test?.items.some(item => item.status === 'pending' || item.status === 'running');
  useEffect(() => {
    if (!saved || !waiting) return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      void api.rubricTest(saved).then(({ test }) => { if (!cancelled) { setTest(test); setError(''); } })
        .catch(err => { if (!cancelled) setError((err as Error).message); });
    }, 3000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [saved?.id, waiting]);
  async function start() {
    if (!saved || busy) return;
    setBusy(true); setError('');
    try { setTest((await api.startRubricTest(saved)).test); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  async function retry(itemId: string) {
    if (!saved || busy) return;
    setBusy(true); setError('');
    try { setTest((await api.retryRubricTestItem(saved, itemId)).test); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  const completed = test?.items.filter(item => item.status === 'completed').length ?? 0;
  return <section className="adjustment-testing" aria-label="Revised rubric test">
    <div className="adjustment-testing-heading">
      <div><span className="overline">Testing</span><h2>Model outputs under the revised rubric</h2></div>
      {!test && saved && !loading && <Button primary type="button" disabled={busy} onClick={() => void start()}>{busy ? 'Starting…' : `Run test on all ${run.total} ${run.total === 1 ? t.item : t.items}`}</Button>}
    </div>
    {error && <div className="error-banner" role="alert">{error}</div>}
    {loading && <p role="status">Loading saved test results…</p>}
    {!saved && <p className="muted">Model testing is available for a saved pilot. This example preview does not send model requests.</p>}
    {saved && !loading && !test && <p className="muted">{saved.settings.provider === 'demo_preset'
      ? `Compare the revised rubric with the saved preset response for this ${t.item}. No model request is made.`
      : `Run the saved revised rubric on every frozen ${t.item} in this pilot. Each ${t.item} makes one model request; results are saved here as they finish.`}</p>}
    {test && <p className="adjustment-testing-progress" role="status">{completed} of {test.items.length} complete{waiting ? ' · Testing in progress' : ''}{test.workerRunning === false && waiting ? ' · Waiting for the local worker' : ''}</p>}
    {test && <div className="adjustment-testing-results">{test.items.map(item => {
      const comparing = comparedIds.includes(item.id);
      const originalDecision = saved?.results[item.position]?.result?.decision;
      const revisedDecision = item.result?.decision;
      const humanDecision = saved?.judgments[item.position]?.overall_override;
      const judgmentChanged = !!originalDecision && !!revisedDecision && originalDecision !== revisedDecision;
      const newAgreement = judgmentChanged && !!humanDecision && revisedDecision === humanDecision;
      return <article className={`adjustment-test-item${comparing ? ' comparing' : ''}${judgmentChanged ? ` judgment-changed ${newAgreement ? 'new-agreement' : 'judgment-flipped'}` : ''}`} key={item.id}>
        <div className="adjustment-test-item-heading"><div><div className="adjustment-test-item-kicker"><span className="overline">{t.Item} {item.position + 1}</span>{judgmentChanged && <span className="adjustment-judgment-change">Judgment changed</span>}{newAgreement && <span className="adjustment-new-agreement">New agreement</span>}</div><h3>{item.name}</h3></div>
          <div className="adjustment-test-item-controls">{saved && <button type="button" className="adjustment-card-compare-toggle" aria-pressed={comparing} onClick={() => toggleCompare(item.id)}><Columns2 size={14} aria-hidden="true" />{comparing ? 'Hide comparison' : 'Compare with pilot'}</button>}
          </div></div>
        {!item.result && !comparing && <div className="adjustment-test-overall"><div><strong className="adjustment-llm-label"><Bot size={14} aria-hidden="true" />Overall LLM judgment</strong><span className="muted">Awaiting result</span></div><div><strong>Evidence score</strong><span>—</span></div><div><strong>Human alignment</strong><Alignment humanDecision={humanDecision} revisedDecision={revisedDecision} /></div></div>}
        {comparing && saved ? <CompareResults saved={saved} test={test} item={item} /> : item.result ? <>
          <div className="adjustment-test-overall"><div><strong className="adjustment-llm-label"><Bot size={14} aria-hidden="true" />Overall LLM judgment</strong><span className={`adjustment-test-status ${item.status}`}>{item.result.decision ?? 'No overall decision'}</span></div>
            <div><strong>Evidence score</strong><span>{item.result.score} / 5</span></div>
            <div><strong>Human alignment</strong><Alignment humanDecision={humanDecision} revisedDecision={revisedDecision} /></div></div>
          <p className="adjustment-test-rationale"><strong>Overall rationale</strong>{item.result.rationale}</p>
          <div className="adjustment-test-criteria"><h4>Criterion judgments</h4>{test.criteria.map(criterion => {
            const row = item.result!.criteria[criterion.id];
            if (!row) return null;
            return <details key={criterion.id} className="adjustment-test-criterion">
              <summary><span>{current(criterion).name}</span><span className="adjustment-test-criterion-toggle"><strong>{answerLabel(row.answer)}</strong><ChevronDown size={15} aria-hidden="true" /></span></summary>
              <div className="adjustment-test-criterion-body">
                {row.overview && row.overview !== row.rationale && <p><strong>Summary</strong> {row.overview}</p>}
                <p><strong>Rationale</strong> {row.rationale}</p>
                {row.detail && <><CitedStatement text={row.detail.introduction.text} citations={row.detail.introduction.citations} />
                  <ul>{row.detail.claims.map((claim, index) => <li key={index}><CitedStatement text={claim.text} citations={claim.quote ? [claim.quote] : []} /></li>)}</ul>
                  <CitedStatement text={row.detail.synthesis.text} citations={row.detail.synthesis.citations} /></>}
              </div>
            </details>;
          })}</div>
        </> : item.status === 'failed' || item.status === 'interrupted'
          ? <div className="adjustment-test-failure"><p>{item.error || 'No model result was recorded.'}</p><Button type="button" disabled={busy} onClick={() => void retry(item.id)}><RotateCw size={14} />Retry this {t.item}</Button><small>A retry may make another billed request.</small></div>
          : <p className="muted">{item.status === 'running' ? 'Model request in progress…' : 'Waiting for the local worker…'}</p>}
      </article>})}</div>}
    <div className="actions"><Button type="button" onClick={onBack}><ArrowLeft size={14} />Back to prompt refinement</Button><Button type="button" onClick={onFinish}>Go to workspace</Button></div>
  </section>;
}
