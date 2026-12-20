// UnidadesContext.tsx
import { createContext, useContext, useEffect, useState, ReactNode } from "react";
import { fetchAutoComplete } from "../../utils/dataFetcher";
import { useAuth } from "../AuthContext";


type UnidadesType = {
  [ente: string]: [string, string][]; // { ente: [[unid, idunid], ...] }
};

type UnidadesContextType = {
  unidades: UnidadesType;
  loading: boolean;
};

const UnidadesContext = createContext<UnidadesContextType>({
  unidades: {},
  loading: true,
});

export const useUnidades = () => useContext(UnidadesContext);

export function UnidadesProvider({ children }: { children: ReactNode }) {
  const { user, loading: authLoading } = useAuth();
  const [unidades, setUnidades] = useState<UnidadesType>({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (authLoading) return;
    if (!user) {
      setUnidades({});
      setLoading(false);
      return;
    }

    let cancelled = false;
    const fetchData = async () => {
      setLoading(true);
      try {
        const result = await fetchAutoComplete("", 1, "");
        if (!cancelled) setUnidades(result);
      } catch (err) {
        console.error("❌ Erro ao carregar unidades:", err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    fetchData();
    return () => {
      cancelled = true;
    };
  }, [authLoading, user]);

  return (
    <UnidadesContext.Provider value={{ unidades, loading }}>
      {children}
    </UnidadesContext.Provider>
  );
}
