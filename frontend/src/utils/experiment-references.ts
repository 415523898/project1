import type { ExperimentResult, ToolFigure } from '@/types';
export function experimentFigures(result: ExperimentResult): ToolFigure[] {
    const items = [
        ...(result.figures ?? []),
        ...Object.values(result.methods ?? {}).flatMap((entry) => Array.isArray(entry?.figures) ? (entry.figures as ToolFigure[]) : []),
    ];
    const seen = new Set<string>();
    return items.filter((item) => {
        if (!item?.name || !item.url)
            return false;
        const key = JSON.stringify([item.name, item.url]);
        if (seen.has(key))
            return false;
        seen.add(key);
        return true;
    });
}
export function figureReference(experiment: number | undefined, ordinal: number): string {
    return (experiment ? '实验 ' + experiment + ' ' : '') + '第 ' + ordinal + ' 张图';
}
const identifier = 'exp_[0-9a-f]{8,64}';
const numbered = /实验[ \t]*#?[ \t]*(\d+)/g;
const metadata = new RegExp('(实验[ \\t]*#?[ \\t]*\\d+)[ \\t]*[（(][ \\t]*(?:(?:实验)?ID[ \\t]*[:：]?[ \\t]*)?\\x60?' +
    identifier +
    '\\x60?(?:[ \\t]*[,，;；][^）)\\n]*)?[ \\t]*[）)]', 'gi');
const identity = new RegExp('(?<![A-Za-z0-9_])(?:实验[ \\t]*)?(?:ID[ \\t]*[:：]?[ \\t]*)?\\x60?(' +
    identifier +
    ')(?![A-Za-z0-9_])\\x60?(?:[ \\t]*[,，]?[ \\t]*(?:v|版本[ \\t]*)\\d+)?', 'gi');
const protectedMarkup = /(^[ \t]*(?:\x60{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^[ \t]*(?:\x60{3,}|~{3,})[ \t]*$|$(?![\s\S]))|!?\[[^\]\n]*\]\([^\n)]*\))/gm;
const markdownLink = /^(!?\[)([^\]\n]*)(\]\(([^)\n]*)\))$/;
type FigureReference = {
    experiment: number;
    ordinal: number;
};
export function experimentReferenceFormatter(results: ExperimentResult[]): (text: string) => string {
    const ids = new Map<string, number>();
    const figures = new Map<string, FigureReference[]>();
    for (const result of new Set(results)) {
        const number = result.experiment_number;
        if (!number)
            continue;
        if (result.experiment_id)
            ids.set(result.experiment_id.toLowerCase(), number);
        for (const [index, figure] of experimentFigures(result).entries()) {
            for (const key of [figure.name, figure.url!]) {
                const options = figures.get(key) ?? [];
                if (!options.some((item) => item.experiment === number && item.ordinal === index + 1)) {
                    options.push({ experiment: number, ordinal: index + 1 });
                    figures.set(key, options);
                }
            }
        }
    }
    const names = [...figures.keys()]
        .sort((left, right) => right.length - left.length)
        .map((name) => name.replace(/[$^.*+?()[\]{}|\\]/g, '\\$&'));
    const figuresPattern = names.length
        ? new RegExp('(?<![A-Za-z0-9_.-])\\x60?(' + names.join('|') + ')(?![A-Za-z0-9_.-])\\x60?', 'g')
        : null;
    function formatPart(text: string): string {
        const plain = text.replace(metadata, '$1').replace(identity, (_, id: string) => {
            const experiment = ids.get(id.toLowerCase());
            return experiment ? '实验 ' + experiment : '该实验';
        });
        if (!figuresPattern)
            return plain;
        return plain
            .replace(figuresPattern, (_, name: string, offset: number) => {
            const options = figures.get(name)!;
            const context = plain.slice(0, offset).split(/[。；;！？\n]/).at(-1) ?? '';
            const experiment = Number([...context.matchAll(numbered)].at(-1)?.[1]);
            const matching = options.filter((option) => option.experiment === experiment);
            const choices = matching.length ? matching : options;
            if (choices.length === 1)
                return figureReference(choices[0]!.experiment, choices[0]!.ordinal);
            return matching.length ? '实验 ' + experiment + ' 的图' : '该实验图';
        })
            .replace(/实验[ \t]*(\d+)[ \t]*的?[ \t]*实验 \1 第/g, '实验 $1 第');
    }
    return (text) => text
        .split(protectedMarkup)
        .map((part, index) => {
        if (index % 2 === 0)
            return formatPart(part);
        const link = markdownLink.exec(part);
        if (!link)
            return part;
        const options = figures.get(link[4]!);
        const figure = options?.length === 1 ? options[0] : undefined;
        const label = figure ? figureReference(figure.experiment, figure.ordinal) : formatPart(link[2]!);
        return link[1] + label + link[3];
    })
        .join('');
}
