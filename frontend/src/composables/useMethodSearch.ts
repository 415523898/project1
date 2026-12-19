import { ref } from 'vue';
import type { MethodGraph } from '@/types';
import { searchMethods, searchVersion, supplementDescriptions, type SearchHit, } from '@/utils/method-search';
import { embeddingProfile } from '@/utils/method-search-corpus';
import { latestRequestQueue } from '@/utils/latest-request-queue';
import { isRecord } from '@/utils/records';
export type { SearchHit } from '@/utils/method-search';
type Status = 'idle' | 'ready' | 'failed';
const status = ref<Status>('idle'), query = ref(''), hits = ref<SearchHit[]>([]), error = ref('');
const running = ref(false), submittedQuery = ref(''), guidance = ref(''), emptyMessage = ref('');
let worker: Worker | null = null, sequence = 0, searchSequence = 0, warming: Promise<void> | null = null;
const cache = new Map<string, SearchHit[]>();
const inFlight = new Map<string, Promise<Array<{
    id: string;
    score: number;
}>>>();
const pending = new Map<number, {
    resolve: (value: unknown) => void;
    reject: (error: Error) => void;
}>();
type SemanticResult = Array<{
    id: string;
    score: number;
}>;
function isSemanticResult(value: unknown): value is SemanticResult {
    return (Array.isArray(value) &&
        value.every((item) => isRecord(item) &&
            typeof item.id === 'string' &&
            typeof item.score === 'number' &&
            Number.isFinite(item.score)));
}
type SemanticJob = {
    id: number;
    key: string;
    payload: Record<string, unknown>;
    resolve: (value: SemanticResult) => void;
    reject: (error: Error) => void;
};
let jobSequence = 0;
const enqueue = latestRequestQueue<SemanticJob, {
    found: SemanticResult;
} | {
    error: Error;
}>((job) => job.key, async (job) => {
    try {
        return { found: await call('search', job.payload, isSemanticResult) };
    }
    catch (problem) {
        return { error: problem instanceof Error ? problem : new Error(String(problem)) };
    }
}, (job, result) => {
    if ('found' in result)
        job.resolve(result.found);
    else
        job.reject(result.error);
}, (job) => {
    inFlight.delete(job.key);
    job.reject(new Error('已跳过过期的查询。'));
});
function call<T>(action: 'warm' | 'search', payload: Record<string, unknown>, accepts: (value: unknown) => value is T): Promise<T> {
    const id = ++sequence;
    return new Promise<T>((resolve, reject) => {
        pending.set(id, {
            resolve: (value) => {
                if (accepts(value))
                    resolve(value);
                else
                    reject(new Error('语义检索响应无效。'));
            },
            reject,
        });
        try {
            worker!.postMessage({ id, action, ...payload });
        }
        catch (problem) {
            pending.delete(id);
            reject(problem);
        }
    });
}
function boot(): Worker {
    if (worker)
        return worker;
    worker = new Worker(new URL('../models/method-search.worker.ts', import.meta.url), {
        type: 'module',
    });
    const current = worker;
    worker.onmessage = (event: MessageEvent<unknown>) => {
        const data = event.data;
        if (!isRecord(data) || typeof data.id !== 'number')
            return;
        const entry = pending.get(data.id);
        if (!entry)
            return;
        pending.delete(data.id);
        if (data.ok === true)
            entry.resolve(data.result);
        else if (data.ok === false)
            entry.reject(new Error(typeof data.error === 'string' ? data.error : '语义检索失败。'));
        else
            entry.reject(new Error('语义检索响应无效。'));
    };
    worker.onerror = (event) => {
        if (worker !== current)
            return;
        status.value = 'failed';
        for (const entry of pending.values()) {
            entry.reject(new Error(event.message || '端侧模型加载失败。'));
        }
        pending.clear();
        current.terminate();
        worker = null;
    };
    return worker;
}
async function warm(): Promise<void> {
    if (status.value === 'ready')
        return;
    if (warming)
        return warming;
    warming = Promise.resolve()
        .then(async () => {
        boot();
        await call('warm', {}, (value): value is boolean => typeof value === 'boolean');
        status.value = 'ready';
    })
        .catch((problem) => {
        status.value = 'failed';
        throw problem;
    })
        .finally(() => {
        warming = null;
    });
    return warming;
}
async function lookupSemantic(graph: MethodGraph, text: string, key: string, request: number): Promise<SemanticResult> {
    if (status.value !== 'ready')
        await warm();
    if (request !== searchSequence)
        return [];
    let inference = inFlight.get(key);
    if (!inference) {
        inference = new Promise<SemanticResult>((resolve, reject) => enqueue({
            id: ++jobSequence,
            key,
            payload: {
                query: text,
                limit: graph.cards.length,
                documents: graph.cards.map((card) => ({ id: card.id, text: embeddingProfile(card) })),
            },
            resolve,
            reject,
        }));
        inFlight.set(key, inference);
        void inference
            .finally(() => {
            if (inFlight.get(key) === inference)
                inFlight.delete(key);
        })
            .catch(() => { });
    }
    return await inference;
}
async function run(graph: MethodGraph): Promise<void> {
    const request = ++searchSequence;
    const text = query.value.trim();
    const initial = searchMethods(graph.cards, text);
    submittedQuery.value = text;
    guidance.value = initial.guidance;
    emptyMessage.value = initial.emptyMessage;
    error.value = '';
    if (!text) {
        enqueue.discardQueued();
        hits.value = [];
        running.value = false;
        return;
    }
    const key = `${text.normalize('NFKC')}\n${searchVersion(graph.cards)}`;
    enqueue.discardQueued(key);
    const saved = cache.get(key);
    if (saved) {
        hits.value = saved;
        running.value = false;
        return;
    }
    hits.value = [];
    running.value = true;
    try {
        const semantic = await lookupSemantic(graph, text, key, request);
        if (request !== searchSequence)
            return;
        hits.value = supplementDescriptions(initial.hits, semantic, graph.cards, text);
        cache.set(key, hits.value);
        if (cache.size > 40)
            cache.delete(cache.keys().next().value!);
    }
    catch (problem) {
        if (request !== searchSequence)
            return;
        hits.value = [];
        guidance.value = '';
        emptyMessage.value = '';
        error.value = problem instanceof Error ? problem.message : String(problem);
    }
    finally {
        if (request === searchSequence)
            running.value = false;
    }
}
function cancel(): void {
    searchSequence++;
    enqueue.discardQueued();
    if (running.value)
        submittedQuery.value = '';
    running.value = false;
}
function clear(): void {
    cancel();
    query.value = '';
    submittedQuery.value = '';
    hits.value = [];
    guidance.value = '';
    emptyMessage.value = '';
    error.value = '';
}
export function useMethodSearch() {
    return {
        query,
        submittedQuery,
        hits,
        running,
        error,
        run,
        clear,
        cancel,
        guidance,
        emptyMessage,
    };
}
