/** 분류 기준의 편집 원본은 config/voc_catalog.json. 화면과 서버가 함께 읽는다. */
import catalog from '../../config/voc_catalog.json';

export const TAXONOMY_VERSION = catalog.version;
export const TAXONOMY = catalog.taxonomy;
export type TaxonomyKey = keyof typeof TAXONOMY;
export type TaxonomyValue<K extends TaxonomyKey> = (typeof TAXONOMY)[K]['options'][number];
export type Classification = { [K in TaxonomyKey]: string };
export const TAXONOMY_ORDER = catalog.order as TaxonomyKey[];
export const DEPT_FULL_NAME: Record<string, string> = catalog.departmentNames;
export const DRAFT_VALUES = catalog.draftValues;
export function classificationOptions(key: TaxonomyKey): string[] {
  return [
    ...TAXONOMY[key].options,
    ...(!TAXONOMY[key].required ? [DRAFT_VALUES.notApplicable] : []),
    DRAFT_VALUES.unknown,
  ];
}
export function classificationLabel(key: TaxonomyKey, value?: string): string {
  return value || (TAXONOMY[key].required ? DRAFT_VALUES.unknown : DRAFT_VALUES.notApplicable);
}
export function deptFromPath(path: string): string | null {
  const aliases: Record<string, string> = catalog.departmentAliases;
  const hits = new Set<string>();
  for (const entry of path
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)) {
    const leaf = entry.split('>').at(-1)!.trim();
    const direct = aliases[entry] ?? aliases[leaf] ?? (leaf in DEPT_FULL_NAME ? leaf : null);
    if (direct) hits.add(direct);
    else
      for (const [name, code] of Object.entries(aliases))
        if (entry.endsWith(` ${name}`)) hits.add(code);
  }
  return hits.size === 1 ? [...hits][0] : null;
}
