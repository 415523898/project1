import bash from 'highlight.js/lib/languages/bash';
import c from 'highlight.js/lib/languages/c';
import cpp from 'highlight.js/lib/languages/cpp';
import css from 'highlight.js/lib/languages/css';
import java from 'highlight.js/lib/languages/java';
import javascript from 'highlight.js/lib/languages/javascript';
import json from 'highlight.js/lib/languages/json';
import matlab from 'highlight.js/lib/languages/matlab';
import plaintext from 'highlight.js/lib/languages/plaintext';
import python from 'highlight.js/lib/languages/python';
import r from 'highlight.js/lib/languages/r';
import sql from 'highlight.js/lib/languages/sql';
import typescript from 'highlight.js/lib/languages/typescript';
import xml from 'highlight.js/lib/languages/xml';
import yaml from 'highlight.js/lib/languages/yaml';
import { createLowlight } from 'lowlight';
const languages = {
    python,
    javascript,
    typescript,
    sql,
    r,
    matlab,
    bash,
    json,
    plaintext,
    c,
    cpp,
    css,
    java,
    xml,
    yaml,
};
export const codeLowlight = createLowlight(languages);
const aliases = new Map([
    ['py', 'python'],
    ['js', 'javascript'],
    ['ts', 'typescript'],
    ['sh', 'bash'],
    ['shell', 'bash'],
    ['text', 'plaintext'],
    ['txt', 'plaintext'],
    ['c++', 'cpp'],
    ['html', 'xml'],
    ['yml', 'yaml'],
]);
export function sourceLanguage(language: unknown) {
    if (typeof language !== 'string')
        return '';
    const value = language.toLowerCase();
    return Object.hasOwn(languages, value) ? value : (aliases.get(value) ?? '');
}
type CodeToken = ReturnType<typeof codeLowlight.highlight>['children'][number];
function tokenNode(token: CodeToken): Node {
    if (token.type === 'text')
        return document.createTextNode(token.value);
    if (token.type !== 'element')
        return document.createTextNode('');
    const span = document.createElement('span');
    if (Array.isArray(token.properties.className))
        span.className = token.properties.className.join(' ');
    span.append(...token.children.map(tokenNode));
    return span;
}
export function paintCodeTokens(element: HTMLElement, language: string) {
    const code = element.textContent;
    if (!code)
        return;
    const grammar = sourceLanguage(language);
    if (language && !grammar)
        return;
    const tokens = grammar ? codeLowlight.highlight(grammar, code) : codeLowlight.highlightAuto(code);
    element.replaceChildren(...tokens.children.map(tokenNode));
}
