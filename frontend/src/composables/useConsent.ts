import { ref } from 'vue';
const CONSENT_KEY = 'forest-consent-v1';
const SEEN_KEY = 'forest-consent-seen-v1';
function stored(): 'yes' | 'local' | null {
    try {
        const value = localStorage.getItem(CONSENT_KEY);
        return value === 'yes' || value === 'local' ? value : null;
    }
    catch {
        return null;
    }
}
function seen(): boolean {
    try {
        return localStorage.getItem(SEEN_KEY) === '1';
    }
    catch {
        return false;
    }
}
const choice = stored();
const agreed = ref(choice !== 'local');
const reviewed = ref(choice !== null || seen());
const request = ref(0);
function choose(value: 'yes' | 'local'): void {
    agreed.value = value === 'yes';
    reviewed.value = true;
    try {
        localStorage.setItem(CONSENT_KEY, value);
    }
    catch {
        void 0;
    }
}
export function useConsent() {
    return {
        agreed,
        reviewed,
        request,
        accept(): void {
            choose('yes');
        },
        localOnly(): void {
            choose('local');
        },
        dismiss(): void {
            reviewed.value = true;
            try {
                localStorage.setItem(SEEN_KEY, '1');
            }
            catch {
                void 0;
            }
        },
        revoke(): void {
            reviewed.value = false;
            request.value += 1;
        },
    };
}
