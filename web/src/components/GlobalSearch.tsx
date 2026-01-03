import { useState, useRef, useEffect } from "react";
import { formatTimestamp } from "../lib/format";
import type { GlobalSearchResult } from "../lib/types";

type GlobalSearchProps = {
  searchQuery: string;
  onSearchChange: (query: string) => void;
  results: GlobalSearchResult[];
  onResultClick: (result: GlobalSearchResult) => void;
  placeholder?: string;
};

export const GlobalSearch = ({
  searchQuery,
  onSearchChange,
  results,
  onResultClick,
  placeholder = "Search all logs..."
}: GlobalSearchProps) => {
  const [showResults, setShowResults] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setShowResults(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    setSelectedIndex(-1);
  }, [searchQuery, results]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (!showResults || results.length === 0) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIndex(prev => (prev < results.length - 1 ? prev + 1 : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIndex(prev => (prev > 0 ? prev - 1 : results.length - 1));
    } else if (e.key === "Enter" && selectedIndex >= 0) {
      e.preventDefault();
      onResultClick(results[selectedIndex]);
      setShowResults(false);
    } else if (e.key === "Escape") {
      setShowResults(false);
    }
  };

  const highlightText = (text: string, query: string) => {
    if (!query) return text;
    const regex = new RegExp(`(${query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi');
    const parts = text.split(regex);
    return parts.map((part, idx) =>
      regex.test(part) ? (
        <span key={idx} className="search-highlight">{part}</span>
      ) : (
        <span key={idx}>{part}</span>
      )
    );
  };

  return (
    <div className="global-search-bar" ref={containerRef}>
      <input
        type="text"
        className="global-search-input"
        placeholder={placeholder}
        value={searchQuery}
        onChange={(e) => {
          onSearchChange(e.target.value);
          setShowResults(true);
        }}
        onFocus={() => {
          if (searchQuery && results.length > 0) {
            setShowResults(true);
          }
        }}
        onKeyDown={handleKeyDown}
      />
      <span className="badge">{results.length}</span>

      {showResults && searchQuery && results.length > 0 && (
        <div className="global-search-results">
          {results.slice(0, 20).map((result, idx) => (
            <div
              key={result.id}
              className={`search-result-item ${idx === selectedIndex ? 'critical-highlight' : ''}`}
              onClick={() => {
                onResultClick(result);
                setShowResults(false);
              }}
              style={{ cursor: 'pointer' }}
            >
              <div className="search-result-header">
                <span className="badge">{result.source}</span>
                <span className="timestamp">{formatTimestamp(result.ts)}</span>
                {result.taskId && (
                  <span className="badge">Task {result.taskId}</span>
                )}
              </div>
              <div className="search-result-body">
                {highlightText(result.message, searchQuery)}
              </div>
            </div>
          ))}
          {results.length > 20 && (
            <div style={{
              padding: '8px 12px',
              textAlign: 'center',
              color: 'var(--muted)',
              fontSize: 12
            }}>
              Showing 20 of {results.length} results
            </div>
          )}
        </div>
      )}
    </div>
  );
};
