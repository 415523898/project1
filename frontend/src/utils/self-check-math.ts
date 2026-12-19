import katex from 'katex';
const protectedPart = /(`{3,}[\s\S]*?`{3,}|~{3,}[\s\S]*?~{3,}|`[^`\n]*`|\$\$[\s\S]*?\$\$|(?<!\\)\$[^$\n]+\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|https?:\/\/[^\s)]+)/g;
const equation = /(?<![\w./+-])[A-Za-z][A-Za-z0-9_]*(?:\([A-Za-z0-9_, ]+\))?[ \t]*=[ \t]*[A-Za-z0-9_Σ∑+\-−*/^|().,{} ]+/g;
function balanced(text: string): boolean {
    const stack: string[] = [];
    for (const character of text) {
        if (character === '(' || character === '{')
            stack.push(character);
        if (character === ')' && stack.pop() !== '(')
            return false;
        if (character === '}' && stack.pop() !== '{')
            return false;
    }
    return !stack.length && (text.match(/\|/g)?.length ?? 0) % 2 === 0;
}
function renderable(segment: string): string {
    return segment.replace(equation, (match) => {
        const source = match.trimEnd();
        const trailing = match.slice(source.length);
        if (/[A-Za-z]{2,}/.test(source) ||
            !source.split('=')[1]?.trim() ||
            /[+\-−/*^,]$/.test(source) ||
            !balanced(source))
            return match;
        const tex = source
            .replace(/[Σ∑]/g, '\\sum ')
            .replace(/−/g, '-')
            .replace(/\^\(([^()]*)\)/g, '^{$1}');
        try {
            katex.renderToString(tex, {
                displayMode: true,
                throwOnError: true,
                trust: false,
                strict: 'ignore',
            });
            return `$${tex}$${trailing}`;
        }
        catch {
            return match;
        }
    });
}
export function selfCheckMath(text: string): string {
    let result = '', last = 0;
    for (const match of text.matchAll(protectedPart)) {
        result += renderable(text.slice(last, match.index)) + match[0];
        last = match.index! + match[0].length;
    }
    return result + renderable(text.slice(last));
}
