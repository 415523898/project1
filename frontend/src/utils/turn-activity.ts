import type { ChatTurn, TurnActivity } from '@/types';
import { assistantDisplay } from './assistant-display';
export function activities(turn: ChatTurn): TurnActivity[] {
    if (turn.activity)
        return turn.activity;
    const blocks: TurnActivity[] = (turn.tools ?? []).map((_, index) => ({ kind: 'tool', index }));
    if (turn.answer)
        blocks.push({
            kind: 'message',
            text: turn.answer,
            phase: turn.status === 'complete' ? 'final' : 'working',
        });
    return blocks;
}
export function answerBlocks(turn: ChatTurn): TurnActivity[] {
    return activities(turn).filter((item) => item.kind === 'message' && item.phase !== 'working' && Boolean(item.text.trim()));
}
export function processBlocks(turn: ChatTurn): TurnActivity[] {
    return activities(turn).filter((item) => item.kind === 'tool' ||
        item.kind === 'reasoning' ||
        (item.kind === 'message' && item.phase === 'working'));
}
function syncAnswer(turn: ChatTurn): void {
    turn.answer = answerBlocks(turn)
        .flatMap((item) => (item.kind === 'message' ? [item.text] : []))
        .join('');
}
export function appendActivityText(turn: ChatTurn, text: string, step?: number): void {
    if (!text)
        return;
    turn.activity ??= activities(turn);
    const last = turn.activity.at(-1);
    if (last?.kind === 'message' && !last.phase && (step === undefined || last.step === step))
        last.text += text;
    else
        turn.activity.push({ kind: 'message', text, step });
    syncAnswer(turn);
}
export function appendReasoningText(turn: ChatTurn, text: string, step?: number): void {
    if (!text)
        return;
    turn.activity ??= activities(turn);
    const last = turn.activity.at(-1);
    if (last?.kind === 'reasoning' && (step === undefined || last.step === step))
        last.text += text;
    else
        turn.activity.push({ kind: 'reasoning', text, step });
}
export function endActivityMessage(turn: ChatTurn, phase: 'working' | 'final', step?: number): void {
    const message = turn.activity
        ?.slice()
        .reverse()
        .find((item) => item.kind === 'message' && (step === undefined || item.step === step));
    if (message?.kind === 'message')
        message.phase = phase;
    syncAnswer(turn);
}
export function resetActivityMessage(turn: ChatTurn, step?: number): void {
    const blocks = turn.activity;
    if (!blocks)
        return;
    for (let index = blocks.length - 1; index >= 0; index--) {
        const block = blocks[index];
        if (!block ||
            block.kind !== 'message' ||
            block.phase ||
            (step !== undefined && block.step !== step))
            continue;
        blocks.splice(index, 1);
        syncAnswer(turn);
        return;
    }
}
export function appendActivityTool(turn: ChatTurn, index: number): void {
    turn.activity ??= activities(turn);
    endActivityMessage(turn, 'working');
    if (!turn.activity.some((item) => item.kind === 'tool' && item.index === index)) {
        turn.activity.push({ kind: 'tool', index });
    }
}
export function finishActivity(turn: ChatTurn): void {
    const last = turn.activity?.at(-1);
    if (last?.kind === 'message' && last.phase !== 'working')
        last.phase = 'final';
}
export function replyText(turn: ChatTurn, format?: (text: string) => string): string {
    const text = activities(turn)
        .flatMap((item) => item.kind === 'message' && item.phase === 'final'
        ? [assistantDisplay(item.text).text]
        : [])
        .filter((text) => text.trim())
        .join('\n\n');
    return format ? format(text) : text;
}
export function hasFinalAnswer(turn: ChatTurn): boolean {
    return activities(turn).some((item) => item.kind === 'message' &&
        item.phase === 'final' &&
        Boolean(assistantDisplay(item.text).text.trim()));
}
export function previewAnswer(turn: ChatTurn, format?: (text: string) => string): string {
    if (turn.status === 'complete')
        return replyText(turn, format);
    const last = activities(turn)
        .slice()
        .reverse()
        .find((item) => item.kind === 'message');
    const text = last?.kind === 'message' ? assistantDisplay(last.text).text : '';
    return format ? format(text) : text;
}
