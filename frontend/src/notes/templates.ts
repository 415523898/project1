import type { JSONContent } from '@tiptap/core';
const text = (value: string): JSONContent => ({ type: 'text', text: value });
export const paragraph = (value = ''): JSONContent => ({
    type: 'paragraph',
    ...(value ? { content: [text(value)] } : {}),
});
export const blankNote = (): JSONContent => ({ type: 'doc', content: [paragraph()] });
export function fold(label: string, content: JSONContent[] = [paragraph()]): JSONContent {
    return {
        type: 'details',
        attrs: { open: true },
        content: [
            { type: 'detailsSummary', content: [text(label)] },
            { type: 'detailsContent', content },
        ],
    };
}
function sections(...titles: string[]) {
    return titles.flatMap((title) => [
        { type: 'heading', attrs: { level: 2 }, content: [text(title)] },
        paragraph(),
    ]);
}
export const noteTemplates = [
    { id: 'blank', label: '空白笔记', hint: '从空白开始', create: () => [paragraph()] },
    {
        id: 'checklist',
        label: '学习清单',
        hint: '要做的事、已完成、下次继续',
        create: (): JSONContent[] => [
            {
                type: 'taskList',
                content: ['要做的事', '下次继续'].map((title) => ({
                    type: 'taskItem',
                    attrs: { checked: false },
                    content: [paragraph(title)],
                })),
            },
            ...sections('已完成'),
        ],
    },
    {
        id: 'illustrated',
        label: '图文随记',
        hint: '一句话、图片与图注、自己的观察',
        create: () => [paragraph(), ...sections('图片与图注', '自己的观察')],
    },
    {
        id: 'review',
        label: '实验复盘',
        hint: '问题、过程、结果、下一步',
        create: () => sections('想验证什么', '怎么做的', '结果怎么看', '下次怎么改'),
    },
    {
        id: 'guide',
        label: '长文攻略',
        hint: '结论、条件、步骤和补充材料',
        create: () => [...sections('先说结论', '适用条件', '操作步骤', '常见问题'), fold('补充材料')],
    },
    {
        id: 'outline',
        label: '思维笔记',
        hint: '可折叠的中心主题与分支',
        create: () => [fold('中心主题', [fold('想法一'), fold('想法二')])],
    },
];
