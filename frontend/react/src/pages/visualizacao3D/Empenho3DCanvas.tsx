import { Dispatch, SetStateAction, useCallback, useEffect, useRef, useState } from "react";
import { Canvas } from "@react-three/fiber";
import { OrbitControls, GizmoHelper, GizmoViewport } from "@react-three/drei";
import { fetchAllEmpenhos3D, fetchAutoComplete } from "../../utils/dataFetcher";
import { Empenho3DItem, Empenhos3DPagination } from "./types";
import { PerspectiveCamera } from "three";
import { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { AutoRotatePause } from "./AutoRotatePause";
import { Sphere } from "../../components/SphereComponent"
import { Suggestion } from '../consultaEmpenhos/types'
import { ModalCanvas3D } from "./ModalCanvas3D";

interface canvasprops {
  ente: string;
  unidade: string;
  setabrir3d: Dispatch<SetStateAction<boolean>>;
}

const PAGE_SIZE = 500;
const MAX_RENDERED_POINTS = 5000;
const EMPTY_PAGINATION: Empenhos3DPagination = {
  limit: PAGE_SIZE,
  offset: 0,
  total: 0,
  has_more: false,
  next_offset: null,
};

export default function Empenho3DCanvas({ente, unidade, setabrir3d}: canvasprops) {

  const [data, setData] = useState<Empenho3DItem[]>([]);
  const [hoveredItem, setHoveredItem] = useState<Empenho3DItem | null>(null);
  const [selectedElem, setSelectedElem] = useState<Empenho3DItem | null>(null);
  const [selectedEmpenho, setSelectedEmpenho] = useState<Empenho3DItem | null>(null);
  const [selectedAbrirMais, setSelectedAbrirMais] = useState<boolean>(false);
  const prevAbrirMais = useRef<boolean | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [pagination, setPagination] = useState<Empenhos3DPagination>(EMPTY_PAGINATION);
  const [consultaElem, setConsultaElem] = useState<string>("");
  const [suggestionsElemDespesa, setSuggestionsElemDespesa] = useState<Suggestion[]>([])

  const cameraRef = useRef<PerspectiveCamera>(null);
  const controlsRef = useRef<OrbitControlsImpl | null>(null);
  const timeoutRef = useRef<NodeJS.Timeout | null>(null);
  const autocompleteRequest = useRef<AbortController | null>(null);
  const dataRequest = useRef<AbortController | null>(null);

  useEffect(() => () => {
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    autocompleteRequest.current?.abort();
    dataRequest.current?.abort();
  }, []);

  const centerScene = useCallback((items: Empenho3DItem[]) => {
    if (items.length && cameraRef.current && controlsRef.current) {
      const cx = items.reduce((sum, p) => sum + p.x, 0) / items.length;
      const cy = items.reduce((sum, p) => sum + p.y, 0) / items.length;
      const cz = items.reduce((sum, p) => sum + p.z, 0) / items.length;

      controlsRef.current.target.set(cx, cy, cz);
      cameraRef.current.lookAt(cx, cy, cz);
      controlsRef.current.update();
    }
  }, []);

  const filtroAtual = selectedElem !== null && selectedAbrirMais
    ? selectedElem.elemdespesatce
    : "";

  const loadData = useCallback(async (offset: number, append: boolean) => {
    dataRequest.current?.abort();
    const controller = new AbortController();
    dataRequest.current = controller;
    const remaining = MAX_RENDERED_POINTS - (append ? data.length : 0);
    const limit = Math.min(PAGE_SIZE, remaining);
    if (limit <= 0) return;

    setLoading(true);
    setError(null);
    try {
      const response = await fetchAllEmpenhos3D(
        filtroAtual,
        ente,
        unidade,
        limit,
        offset,
        controller.signal
      );
      if (controller.signal.aborted) return;
      const nextItems = append ? [...data, ...response.items] : response.items;
      setData(nextItems);
      setPagination(response.pagination);
      centerScene(nextItems);
    } catch (loadError) {
      if (!controller.signal.aborted) {
        setError(loadError instanceof Error ? loadError.message : "Erro ao carregar a projeção 3D.");
        if (!append) {
          setData([]);
          setPagination(EMPTY_PAGINATION);
        }
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [centerScene, data, ente, filtroAtual, unidade]);

useEffect(() => {
  setData([]);
  setPagination(EMPTY_PAGINATION);
  loadData(0, false);
  return () => dataRequest.current?.abort();
  // A troca do recorte reinicia a paginação; páginas adicionais são carregadas pelo botão.
}, [ente, unidade, filtroAtual]);

  useEffect(() => {
    if (selectedAbrirMais) {
      setLoading(true);
    }

    if (prevAbrirMais.current === true && selectedAbrirMais === false) {
      // só roda quando mudou de true para false
      setLoading(true);
    }

    prevAbrirMais.current = selectedAbrirMais;
  }, [selectedElem, selectedAbrirMais]);

  
  useEffect(() => {
    const handleEscElem = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSelectedElem(null); // desseleciona um elemento despesa 
      }
    };

    // const handleEscEmpenhos = (event: KeyboardEvent) => {
    //   if (event.key === "Escape") {
    //     setSelectedAbrirMais(false); // fecha o nível dos empenhos_within_elem
    //   }
    // };

    const handleEscItemEmpenho = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSelectedEmpenho(null); // desseleciona um item de empenho
      }
    };

  // if (selectedAbrirMais) { 
  //   window.addEventListener("keydown", handleEscEmpenhos);
  // }
  if (selectedElem && !selectedEmpenho && !selectedAbrirMais) {
    window.addEventListener("keydown", handleEscElem);
  }
  if (selectedElem && selectedEmpenho){
    window.addEventListener("keydown", handleEscItemEmpenho);
  }
  return () => {
    window.removeEventListener("keydown", handleEscElem);
    // window.removeEventListener("keydown", handleEscEmpenhos);
    window.removeEventListener("keydown", handleEscItemEmpenho);
  };
}, [selectedElem, selectedEmpenho, selectedAbrirMais]);


  const handleChange = (value: string) => {
    setConsultaElem(value); 
    
    // Clear existing timer for this field
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    autocompleteRequest.current?.abort();
    if (value.trim().replace(/\s+/g, " ").length < 2) {
      setSuggestionsElemDespesa([]);
      return;
    }

    // Start a new timer
    timeoutRef.current = setTimeout(async () => {
      const controller = new AbortController();
      autocompleteRequest.current = controller;
      try {
        const suggestions = await fetchAutoComplete(
          value, 2, unidade, controller.signal
        );
        if (!controller.signal.aborted) setSuggestionsElemDespesa(suggestions);
      } catch (error) {
        if (!controller.signal.aborted) {
          console.error("Erro ao buscar sugestões:", error);
        }
      }
    }, 300); 
  };

  const handleClick = (value: string) => {
    
    const match = data.find((item) =>
    item.elemdespesatce.includes(value)
    );
    if (match) {
      console.log(value);
      setSelectedElem(match);
    }
  }


  return (
    <div className="flex w-screen h-screen">
      <ModalCanvas3D
        handleChange={handleChange}
        handleClick={handleClick}
        ente={ente}
        unidade={unidade}
        setabrir3d={setabrir3d}
        selectedElem={selectedElem}
        setSelectedElem={setSelectedElem}
        selectedAbrirMais={selectedAbrirMais}
        setSelectedAbrirMais={setSelectedAbrirMais}
        data={data}
        total={pagination.total}
        consultaElem={consultaElem}
        suggestionsElemDespesa={suggestionsElemDespesa}
        setSelectedEmpenho={setSelectedEmpenho}
        selectedEmpenho={selectedEmpenho}
      />

      {/* Área 3D */}
      {loading && data.length === 0 && (
        <div className="flex-1 flex justify-center items-center py-8">
            <div className="animate-spin rounded-full h-8 w-8 border-t-4 border-blue-600 border-opacity-50"></div>
            <span className="ml-3 text-gray-600">Carregando...</span>
        </div>  
      )}

      {!loading && error && data.length === 0 && (
        <div className="flex-1 flex justify-center items-center p-8 text-red-700" role="alert">
          {error}
        </div>
      )}

      {!loading && !error && data.length === 0 && (
        <div className="flex-1 flex justify-center items-center p-8 text-gray-600">
          Nenhuma projeção disponível para este recorte.
        </div>
      )}
      
      {data.length > 0 && (
        <div className="flex-1 relative">
        <Canvas camera={{ position: [0, 0, 5] }}>
          <ambientLight />
          <pointLight position={[10, 10, 10]} />
          <OrbitControls
            ref={controlsRef}
            makeDefault
            autoRotate
            autoRotateSpeed={0.1}
          />
          <AutoRotatePause controlsRef={controlsRef} />
          <perspectiveCamera ref={cameraRef} />
          <GizmoHelper alignment="top-left" margin={[80, 80]}>
            <GizmoViewport axisColors={['#ff0000', '#00ff00', '#0000ff']} labelColor="#fff" />
          </GizmoHelper>

          <>
          {!selectedAbrirMais &&(
            <>
            {data.map((item) => (
            <Sphere
              key={item.id}
              item={item}
              hoveredItem={hoveredItem}
              selectedAbrirMais={selectedAbrirMais}
              setHoveredItem={setHoveredItem}
              setSelectedElem={setSelectedElem}
              setSelectedEmpenho={setSelectedEmpenho}
            />
            ))}
            </>
          )}
          </>

          <>
          {selectedAbrirMais &&(
            <>
            {data.map((item) => (
            <Sphere
              key={item.id}
              item={item}
              hoveredItem={hoveredItem}
              selectedAbrirMais={selectedAbrirMais}
              setHoveredItem={setHoveredItem}
              setSelectedElem={setSelectedElem}
              setSelectedEmpenho={setSelectedEmpenho}
            />
            ))}
            </>
          )}
          </>
          
          
        </Canvas>
        {loading && (
          <div className="absolute top-5 right-5 rounded bg-white px-3 py-2 text-sm text-gray-700 shadow">
            Carregando pontos...
          </div>
        )}
        {!loading && error && (
          <div className="absolute top-5 right-5 max-w-sm rounded bg-red-50 px-3 py-2 text-sm text-red-700 shadow" role="alert">
            {error}
          </div>
        )}
        {!loading && pagination.has_more && data.length < MAX_RENDERED_POINTS && (
          <button
            type="button"
            className="absolute bottom-5 right-5 px-4 py-2 rounded bg-blue-600 text-white hover:bg-blue-700"
            onClick={() => loadData(pagination.next_offset || data.length, true)}
          >
            Carregar mais ({data.length} de {pagination.total})
          </button>
        )}
        {pagination.has_more && data.length >= MAX_RENDERED_POINTS && (
          <div className="absolute bottom-5 right-5 max-w-sm rounded bg-white p-3 text-sm text-gray-700 shadow">
            Limite de {MAX_RENDERED_POINTS} pontos atingido. Selecione um elemento mais específico.
          </div>
        )}
      </div>
      )}
      
    </div>
  );
};
