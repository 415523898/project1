import type { TurnImage } from '@/types';
const ACCEPTED = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
const MAX_SIDE = 1280;
const MAX_CHARS = 700000;
export const MAX_IMAGES = 2;
export function isImage(file: File): boolean {
    if (ACCEPTED.includes(file.type))
        return true;
    return /\.(png|jpe?g|webp|gif)$/i.test(file.name);
}
function load(file: File): Promise<HTMLImageElement> {
    return new Promise((resolve, reject) => {
        const url = URL.createObjectURL(file);
        const element = new Image();
        element.onload = () => {
            URL.revokeObjectURL(url);
            resolve(element);
        };
        element.onerror = () => {
            URL.revokeObjectURL(url);
            reject(new Error('这张图片读不出来。'));
        };
        element.src = url;
    });
}
export async function prepareImage(file: File): Promise<TurnImage> {
    const element = await load(file);
    const width = element.naturalWidth || element.width;
    const height = element.naturalHeight || element.height;
    if (!width || !height)
        throw new Error('这张图片没有可用的画面。');
    const scale = Math.min(1, MAX_SIDE / Math.max(width, height));
    const targetWidth = Math.max(1, Math.round(width * scale));
    const targetHeight = Math.max(1, Math.round(height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = targetWidth;
    canvas.height = targetHeight;
    const context = canvas.getContext('2d');
    if (!context)
        throw new Error('这个浏览器无法处理图片。');
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, targetWidth, targetHeight);
    context.drawImage(element, 0, 0, targetWidth, targetHeight);
    let quality = 0.86;
    let data = canvas.toDataURL('image/jpeg', quality);
    while (data.length > MAX_CHARS && quality > 0.4) {
        quality = Math.round((quality - 0.15) * 100) / 100;
        data = canvas.toDataURL('image/jpeg', quality);
    }
    if (data.length > MAX_CHARS)
        throw new Error('图片太大，先裁剪或压缩再上传。');
    return {
        data_url: data,
        name: file.name,
        width: targetWidth,
        height: targetHeight,
        source_width: width,
        source_height: height,
        bytes: Math.round(data.length * 0.75),
    };
}
