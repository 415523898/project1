import type { MethodCard } from '@/types';
import { SEARCH_PROFILES } from '@/utils/method-search-corpus';
export function readSearchIntent(input: string) {
    const query = input.normalize('NFKC').toLowerCase();
    const paired = /配对|同一批|同一组.*前后|重复测量|相同(?:对象|学生|患者)|\bpaired\b/.test(query);
    const independent = /相互独立|互相独立|独立样本|不同的人|不同(?:批|组).*对象|\bindependent\b/.test(query);
    const samples = paired === independent ? '' : paired ? 'paired' : 'independent';
    const groups = /三组|多组|多次测量|多个条件|三个.*时点/.test(query)
        ? 'many'
        : /两[组批]|2组|前后各|前后.*(?:两次|一次)|前后配对/.test(query)
            ? 'two'
            : '';
    const compare = Boolean(groups || samples) &&
        /比较|差[异别距]|不同|变化|均值|检验|方差分析前提|二值.*重复测量|compare|difference/.test(query);
    const distribution = /非参数|偏态|非正态|不(?:近似|符合|服从)正态|不满足.*(?:正态|方差分析)|正态性.*不成立|nonparametric|skewed/.test(query)
        ? 'nonparametric'
        : /近似正态|服从正态|normally distributed/.test(query)
            ? 'normal'
            : '';
    const missing = /缺失值|缺失数据|空值|空缺|空单元格|空白单元格|空了没填|(?:格子|单元格|字段).{0,8}(?:没填|空着|为空)|missing (?:data|values)|imput(?:e|ation)/.test(query);
    const missingTreatment = missing &&
        !/缺失(?:率|比例|分布)|统计.*缺失|怎么查.*缺失|检查.*(?:缺失|空值)|(?:detect|count|report) missing/.test(query);
    const imbalance = /类别不平衡|样本不平衡|(?:分类|样本数|类别).{0,8}(?:不均衡|不平衡)|只预测多数类|class imbalance/.test(query);
    const sparseTable = /(?:2\s*[×x*]\s*2|四格)\s*列联表/.test(query) &&
        /小样本|频数.{0,6}(?:小于|低于|不足|太低)|稀疏/.test(query);
    const featureSelection = /特征选择|筛选变量|变量筛选|压到[零0]|feature selection/.test(query);
    const featureRelevance = /特征|自变量|预测变量|(?:哪些|哪个|哪几个).{0,6}(?:变量|指标)/.test(query) &&
        /关联|相关|关系|重要|筛选|选择|贡献|影响|作用/.test(query) &&
        !/(?:不|无|没有|非)(?:相关|关联|重要)/.test(query);
    const prediction = /预测|预估|估算|估计|想判断|想知道.*(?:会不会|能不能)|\b(?:predict|forecast)(?:ion|ing)?\b/.test(query) &&
        !/(?:不做|不想|无需)预测|预测(?:区间|误差|准确率|准不准)|预测模型.*(?:评估|评价)|(?:怎么|如何)评估.*预测/.test(query);
    const stated = query.replace(/(?:不是|并非|非)(?:独立样本|配对样本|分类标签|分类|连续量|连续|计数)/g, '');
    const binary = /二值|二分类|是否(?:会|能)?(?:退订|流失|违约|发生|购买|故障|通过|合格)|(?:会不会|能不能)\s*(?!用|做|预测|判断|估计|分析|影响)\p{L}{1,12}|\bbinary\b/u.test(stated);
    const targetSpecified = /目标列|目标变量|因变量/.test(query);
    const target = /目标列[^，。；]*(?:没有说明|未知|未说明)/.test(query)
        ? ''
        : binary
            ? 'binary'
            : /目标(?:列|变量)[^，。；]*(?:分类|标签)|(?:预测|识别).{0,12}(?:类别|分类标签)/.test(stated)
                ? 'categorical'
                : /(?:目标(?:列|变量)|因变量)[^，。；]*(?:计数|次数|件数)|(?:几|多少)\s*(?:次|件|笔|条)(?![\p{L}])|(?:预测|估计|预估).{0,22}(?:次数|故障数|订单数)|\bcount (?:data|outcomes?)\b/u.test(stated)
                    ? 'count'
                    : /(?:目标(?:列|变量)|因变量)[^，。；]*(?:连续|金额|时长)|(?:多少|几)\s*(?:分钟|小时|秒钟|秒)|(?:预测|估计|估算).{0,20}(?:耗时|所需时间|剩余时间)|\bcontinuous (?:target|outcomes?)\b/.test(stated)
                        ? /为正|正的连续|时长|耗时|所需时间|剩余时间|分钟|小时|秒/.test(stated)
                            ? 'positive'
                            : 'continuous'
                        : '';
    const uncertainSeason = /(?:不确定|不清楚|不知道|尚未确认).{0,14}(?:季节性|周期)|是否(?:有|存在)(?:季节性|周期)/.test(query);
    const weekly = /每(?:到|逢)?周末|每周.{0,8}(?:重复|波峰|规律)|\bweekly pattern\b/.test(query);
    const season = uncertainSeason
        ? ''
        : /(?:没有|看不出|不存在|未发现|无)(?:明显的?|稳定的?|固定的?)?\s*(?:季节|周期)|no (?:clear )?seasonality/.test(query)
            ? 'absent'
            : weekly ||
                /季节(?:性|周期)|固定周期|每(?:到|逢)?(?:淡季|旺季|节假日|夏天|冬天)|每(?:月|季度|年).{0,8}(?:重复|波峰|规律)|有(?:明显的?|稳定的?|固定的?)?(?:季节|周期)|\bseasonal(?:ity)?\b/.test(query)
                ? 'present'
                : '';
    const temporal = /时间序列|时间顺序|时序|按时间|历史序列|按(?:天|周|月|小时)记录|每(?:天|日|周|月|小时).{0,8}(?:记[录下]|测量|采样|观测)|(?:每日|日度|月度|季度|逐日|逐月)(?:数据|记录|销量|功率|观测)|\btime series\b/.test(query) || season === 'present';
    const series = /单变量|单一序列|单序列|只有(?:这|那)?一列|只有一个(?:变量|指标|序列)|\bunivariate\b/.test(query)
        ? 'one'
        : /多个(?:时间)?序列|多变量时间序列|\bmultivariate time series\b/.test(query)
            ? 'many'
            : '';
    const volatility = /波动率|条件方差|波动聚集|\bvolatility\b/.test(query);
    const smallSeries = /(?:只有|仅有|就)\s*(?:[4-9]|1\d|[四五六七八九十])\s*(?:个(?:点|数据)|期|条时间记录)|少量时间序列|\bfew time points\b/.test(query);
    const table = /每(?:台|次|个|位|条)|这一次|以往记录|历史记录|已有特征|按样本|表格数据|特征列|\btabular\b/.test(query);
    const grouped = /分层|组内|嵌套数据|重复测量|同一(?:台机器|个客户|人).{0,10}多次|\b(?:grouped|repeated measures)\b/.test(query);
    const varianceWithMean = /方差.{0,10}(?:随均值|和均值).{0,5}(?:增大|增加)|variance (?:grows|increases) with the mean/.test(query);
    const eventTarget = target === 'binary' || target === 'categorical';
    const task = ([
        [compare, 'comparison'],
        [sparseTable, 'sparse-table'],
        [featureRelevance, 'features'],
        [imbalance, 'balance'],
        [missingTreatment && (!prediction || /填补|填充|补齐/.test(query)), 'missing'],
        [prediction && temporal && !eventTarget && !(target === 'positive' && table), 'series'],
        [
            (prediction && (target || targetSpecified || table)) || (target && targetSpecified),
            'prediction',
        ],
        [prediction, 'forecast'],
    ] as const).find(([applies]) => applies)?.[1] ?? '';
    return {
        task,
        samples,
        groups,
        distribution,
        target,
        season,
        weekly,
        series,
        volatility,
        smallSeries,
        grouped,
        targetSpecified,
        varianceWithMean,
        featureSelection,
    };
}
export type SearchIntent = ReturnType<typeof readSearchIntent>;
export function rankSearchIntent(card: MethodCard, intent: SearchIntent): number | null {
    const profile = SEARCH_PROFILES[card.id];
    if (intent.task === 'missing')
        return card.id === 'prep.missing' ? 5 : null;
    if (intent.task === 'balance')
        return card.id === 'prep.balance' ? 5 : null;
    if (intent.task === 'sparse-table')
        return card.id === 'test.fisher' ? 5 : null;
    if (intent.task === 'comparison') {
        if (!profile?.samples)
            return null;
        if (intent.samples && !profile.samples.includes(intent.samples))
            return null;
        if (intent.groups && profile.groups && !profile.groups.includes(intent.groups))
            return null;
        if (profile.target === 'binary' && intent.target !== 'binary')
            return null;
        if (intent.distribution && profile.distribution && intent.distribution !== profile.distribution)
            return null;
        if (intent.distribution === 'nonparametric' && card.id === 'test.anova')
            return null;
        return 3;
    }
    const forecast = profile?.temporalForecast || card.outputs.includes('时序预测值');
    const predictor = card.kind === '预测模型';
    if ((intent.task === 'series' || intent.task === 'forecast') && forecast) {
        if (card.id === 'series.garch')
            return intent.volatility ? 8 : null;
        if (intent.volatility)
            return null;
        if (card.id === 'series.gm11')
            return intent.smallSeries ? 7 : null;
        if (card.id === 'series.var')
            return intent.series === 'many' ? 7 : null;
        if (intent.series === 'many')
            return null;
        if (card.id === 'series.sarima') {
            if (intent.season === 'absent')
                return null;
            return intent.season === 'present' ? 7 : 3;
        }
        return intent.season === 'present' ? 3 : 6;
    }
    if (intent.task === 'series')
        return null;
    if (intent.task === 'forecast' || intent.task === 'prediction') {
        if (!predictor || intent.volatility)
            return null;
        if (card.id === 'model.robust')
            return null;
        if (!intent.grouped && ['model.gee', 'model.glmm', 'model.mixed'].includes(card.id))
            return null;
        if (intent.target === 'binary' || intent.target === 'categorical') {
            if (!card.tasks.includes('classification'))
                return null;
            if (profile?.target === 'categorical' || profile?.target === 'binary')
                return 7;
            return card.tasks.includes('regression') ? 3 : 4;
        }
        if (intent.target === 'count')
            return profile?.target === 'count' ? 8 : null;
        if (intent.target === 'continuous' || intent.target === 'positive') {
            if (!card.tasks.includes('regression') || profile?.target === 'count')
                return null;
            if (profile?.target === 'continuous')
                return 7;
            if (profile?.target === 'positive')
                return intent.target === 'positive' && intent.varianceWithMean ? 8 : null;
            return 3;
        }
        if (intent.task === 'forecast')
            return profile?.target === 'continuous' ? 4 : 0;
        return ['model.linear', 'model.logistic', 'ml.random_forest'].includes(card.id) ? 3 : 0;
    }
    if (intent.task === 'features') {
        if (intent.featureSelection && /特征选择|变量选择/.test(card.note))
            return 5;
        if ((intent.target === 'binary' || intent.target === 'categorical') &&
            card.inputs.includes('分类变量') &&
            /独立|关联|相关/.test(`${card.when} ${card.note}`))
            return 3;
        if (card.outputs.includes('特征重要性') &&
            (!intent.target ||
                !['binary', 'categorical'].includes(intent.target) ||
                card.tasks.includes('classification')))
            return 3;
    }
    return 0;
}
export function intentGuidance(intent: SearchIntent): string {
    if (intent.task === 'comparison' && (!intent.samples || !intent.distribution))
        return '先确认各组是否来自同一批对象，以及分布情况。若要比较均值，请核对各检验对应的统计量。';
    if (intent.task === 'comparison' &&
        intent.samples === 'paired' &&
        intent.distribution === 'nonparametric' &&
        intent.groups === 'two')
        return '配对数据可以考虑 Wilcoxon 符号秩检验，使用前检查配对差值是否近似对称。';
    if (intent.task === 'series' && intent.season === 'present')
        return intent.weekly
            ? '可优先看季节性模型。每日数据若按周重复，周期为 7。'
            : '可优先看季节性模型。周期长度按一个周期包含的观测点数设置。';
    if (intent.task === 'series' && intent.season === 'absent')
        return '可从非季节模型起步。先确认观测间隔一致，并检查序列的平稳性。';
    if (intent.task === 'series')
        return '按时间顺序预测时，先确认序列数量与平稳性，并检查是否有稳定周期。';
    if (intent.task === 'forecast')
        return '如果只有按时间记录的一列数值，可先看时序预测。如果有多列特征来估计某一次的结果，可补充目标和可用特征。';
    if (intent.task === 'prediction' && intent.target === 'binary')
        return '这个目标可以表示为“是”或“否”。训练时需有历史对象的实际结果。';
    if (intent.task === 'prediction' && intent.target === 'count')
        return '目标是事件次数。选模型前确认每个对象的观察时长，以及方差是否明显超过均值。';
    if (intent.task === 'prediction' && intent.target === 'positive')
        return '目标是连续数值。可用历史记录里的特征和实际测得的数值做回归。';
    if (intent.task === 'prediction' && intent.targetSpecified && !intent.target)
        return '先确认目标列是连续数值、类别标签还是事件次数，再选择模型。';
    if (intent.task === 'features' && (intent.target === 'binary' || intent.target === 'categorical'))
        return '分类变量之间可考虑独立性检验。特征重要性衡量对预测的贡献。';
    return '';
}
