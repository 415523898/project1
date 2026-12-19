import { computed, onScopeDispose, ref, shallowRef, watch, type Ref } from 'vue';
import { NoteRequestError, sessionMemory, subscribeNotes, type NoteScope, type SessionMemory, } from '@/services/notes';
export function useSessionMemory(scope: Ref<NoteScope>, session: Ref<string | null>) {
    const identity = computed(() => JSON.stringify([scope.value, session.value]));
    const state = shallowRef<SessionMemory>();
    const error = ref('');
    let request: AbortController | undefined;
    const loading = ref(false);
    function replace(value: SessionMemory) {
        request?.abort();
        state.value = value;
        error.value = '';
        loading.value = false;
    }
    async function refresh() {
        request?.abort();
        if (!session.value || !scope.value.owner) {
            loading.value = false;
            return;
        }
        const token = new AbortController();
        request = token;
        loading.value = true;
        try {
            const value = await sessionMemory(scope.value, session.value, token.signal);
            if (!token.signal.aborted)
                replace(value);
        }
        catch (problem) {
            if (token.signal.aborted)
                return;
            if (problem instanceof NoteRequestError) {
                error.value =
                    problem.status === 404 && !problem.code
                        ? '当前后端尚未加载记忆接口，请重启后端服务。'
                        : problem.message;
            }
            else {
                error.value = '暂时无法连接笔记服务，请检查本机后端。';
            }
        }
        finally {
            if (request === token)
                loading.value = false;
        }
    }
    watch(identity, (_, __, cleanup) => {
        const unsubscribe = session.value &&
            subscribeNotes(scope.value, (change) => {
                if (change.session === session.value ||
                    change.id === state.value?.note?.id ||
                    !state.value?.note)
                    void refresh();
            });
        if (unsubscribe)
            cleanup(unsubscribe);
        state.value = undefined;
        error.value = '';
        void refresh();
    }, { immediate: true, flush: 'sync' });
    window.addEventListener('focus', refresh);
    onScopeDispose(() => {
        request?.abort();
        window.removeEventListener('focus', refresh);
    });
    return { state, error, loading, refresh, replace };
}
