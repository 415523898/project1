const TASKS: Record<string, string> = {
    classification: '分类',
    regression: '回归',
    clustering: '聚类',
};
export function taskLabel(id?: string | null): string {
    return (id && TASKS[id]) || id || '';
}
