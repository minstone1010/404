import catalog from '../../config/voc_catalog.json';
import type { VocRecord } from '../types';

export interface OutputColumn {
  key: keyof VocRecord;
  header: string;
  width: number;
  masked?: boolean;
  memo?: string;
}
export const OUTPUT_COLUMNS = catalog.columns as OutputColumn[];
export const REQUIRED_HEADERS = catalog.requiredHeaders;
