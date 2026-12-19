export const DETAIL_SECTION_LABELS: Record<string, string> = {
    metrics: '指标',
    params: '实际参数',
    parameters: '参数定义',
    table: '表格',
    diagnostics: '诊断',
    data: '数据概况',
    split: '数据划分',
    explanation: '结果解读',
};
export function detailSectionLabel(section: unknown): string {
    if (typeof section !== 'string' || !section)
        return '详情';
    return DETAIL_SECTION_LABELS[section] ?? section;
}
export interface DetailTable {
    columns: string[];
    rows: unknown[][];
    total: number;
    truncated: boolean;
}
export function detailTable(value: unknown): DetailTable | null {
    if (!value || typeof value !== 'object' || Array.isArray(value))
        return null;
    const record = value as {
        columns?: unknown;
        rows?: unknown;
        total_rows?: unknown;
        truncated?: unknown;
    };
    if (!Array.isArray(record.columns) || !Array.isArray(record.rows))
        return null;
    if (!record.rows.every((row) => Array.isArray(row)))
        return null;
    return {
        columns: record.columns.map(String),
        rows: record.rows as unknown[][],
        total: typeof record.total_rows === 'number' ? record.total_rows : record.rows.length,
        truncated: Boolean(record.truncated),
    };
}
