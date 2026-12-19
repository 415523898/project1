export interface TrashPanelState {
    loading: boolean;
    count: number;
    error: string;
}
export function trashPanelMessage({ loading, count, error }: TrashPanelState): string {
    if (loading)
        return '正在读取回收站…';
    if (count)
        return '选择左侧一篇回收站笔记查看；清空后无法恢复。';
    if (error)
        return '暂时无法读取回收站，请重试。';
    return '移到回收站的笔记会在清空前保留。';
}
