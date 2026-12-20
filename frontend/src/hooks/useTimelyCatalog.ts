import { useRef, useState } from 'react';
import { describeError } from '../api';

type Model = { id: string };

// Independent per-family catalogs; no effects or automatic remote requests.
export function useTimelyCatalog(fetchModels: () => Promise<{ models: Model[] }>,
  plannerSelected: boolean, reviewerSelected: boolean) {
  const [models, setModels] = useState<Model[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [plannerModel, setPlannerModel] = useState('');
  const [reviewerModel, setReviewerModel] = useState('');
  const lock = useRef(false);

  async function refresh() {
    if (lock.current) return;
    lock.current = true;
    setLoading(true);
    setError(null);
    setModels([]);
    setPlannerModel('');
    setReviewerModel('');
    try {
      setModels((await fetchModels()).models);
    } catch (failure) {
      setError(describeError(failure));
    } finally {
      setLoading(false);
      lock.current = false;
    }
  }

  const active = plannerSelected || reviewerSelected;
  const valid = !active || (!loading
    && (!plannerSelected || models.some((model) => model.id === plannerModel))
    && (!reviewerSelected || models.some((model) => model.id === reviewerModel)));
  return { models, loading, error, plannerModel, reviewerModel, setPlannerModel, setReviewerModel,
    refresh, active, valid, plannerSelected, reviewerSelected };
}
