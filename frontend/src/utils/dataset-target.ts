import type { ExperimentResult } from '@/types';
export interface DatasetTargetSource {
    dataset?: string;
    target?: string | null;
}
export interface DatasetTargetFact {
    label: '目标列' | '数据集默认标签';
    value: string;
    note?: string;
}
export function datasetTargetFact(current: DatasetTargetSource | null | undefined, latest: ExperimentResult | null | undefined): DatasetTargetFact {
    const actual = latest?.data ?? null;
    const actualDataset = latest?.dataset || actual?.dataset || '';
    const matches = Boolean(current?.dataset && actualDataset && actualDataset === current.dataset);
    if (matches && actual?.target)
        return { label: '目标列', value: actual.target };
    if (!current?.target)
        return { label: '目标列', value: '' };
    if (matches)
        return { label: '数据集默认标签', value: current.target, note: '本次实验未使用该标签。' };
    if (!actual)
        return {
            label: '数据集默认标签',
            value: current.target,
            note: '目录里的默认配置，本次实验尚未记录是否使用。',
        };
    return {
        label: '数据集默认标签',
        value: current.target,
        note: actualDataset
            ? '上一份实验结果来自其他数据集，本次尚未记录是否使用。'
            : '上一份实验结果未记录数据集，本次尚未记录是否使用。',
    };
}
