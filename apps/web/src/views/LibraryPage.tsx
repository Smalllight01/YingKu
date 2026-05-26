"use client"

import { useEffect, useMemo, useState } from "react"
import { Loader2, Search, X } from "lucide-react"
import { useQuery } from "@tanstack/react-query"

import { getMediaList } from "@/api/endpoints"
import { useNavigate, useParams, useSearchParams } from "@/lib/react-router-compat"
import type { MediaItem, MediaKind } from "@/types/media"
import PosterCard from "@/components/ui/PosterCard"
import { TemplateSelect } from "@/components/ui/TemplateSelect"

const typeFilters: Array<{ key: "all" | MediaKind; label: string }> = [
  { key: "all", label: "全部" },
  { key: "movie", label: "电影" },
  { key: "tv", label: "剧集" },
]

const allGenre = "全部"
const genreFilters = [allGenre, "科幻", "剧情", "动作", "喜剧", "惊悚", "恐怖", "纪录片"]

const sortOptions = [
  { value: "created_at", label: "最新添加" },
  { value: "vote_average", label: "评分最高" },
  { value: "release_date", label: "按年份" },
  { value: "title", label: "按名称" },
]

export default function LibraryPage() {
  const { type } = useParams<{ type: string }>()
  const navigate = useNavigate()
  const [params, setSearchParams] = useSearchParams()
  const routeType = typeFilters.some((item) => item.key === type) ? (type as "all" | MediaKind) : "all"
  const [activeType, setActiveType] = useState<"all" | MediaKind>(routeType)
  const [activeGenre, setActiveGenre] = useState(allGenre)
  const [sortBy, setSortBy] = useState("created_at")
  const [searchTerm, setSearchTerm] = useState(params.get("q") || "")
  const [debouncedSearch, setDebouncedSearch] = useState(params.get("q") || "")

  useEffect(() => {
    if (type === "music") {
      navigate("/library/all", { replace: true })
      return
    }
    if (typeFilters.some((item) => item.key === type)) {
      setActiveType(type as "all" | MediaKind)
    }
  }, [navigate, type])

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(searchTerm.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [searchTerm])

  useEffect(() => {
    const currentQ = params.get("q") || ""
    if (debouncedSearch === currentQ) return
    if (debouncedSearch) setSearchParams({ q: debouncedSearch }, { replace: true })
    else setSearchParams({}, { replace: true })
  }, [debouncedSearch, params, setSearchParams])

  const queryType = activeType === "all" ? undefined : activeType

  const { data, isLoading } = useQuery({
    queryKey: ["media-list", queryType ?? "all", activeGenre, sortBy, debouncedSearch, 100],
    queryFn: () =>
      getMediaList({
        type: queryType,
        sort_by: sortBy,
        q: debouncedSearch || undefined,
        genre: activeGenre === allGenre ? undefined : activeGenre,
        page_size: 100,
      }),
  })

  const items = useMemo(() => {
    return data?.items || []
  }, [data?.items])

  const isSearching = debouncedSearch.length > 0
  const loading = isLoading

  return (
    <section className="template-section reveal library-page">
      <div className="template-container">
        <div className="section-head library-head">
          <div className="library-title-block">
            <h2>{isSearching ? "搜索结果" : "媒体库"}</h2>
            <span className="library-mobile-count">{isSearching ? `${items.length} 个结果` : `${items.length} 部作品`}</span>
          </div>
          <div className="sort-row">
            <span className="library-count">{isSearching ? `全库搜索 · ${items.length} 个结果` : `${items.length} 部作品`}</span>
            <TemplateSelect
              value={sortBy}
              options={sortOptions}
              onValueChange={setSortBy}
              disabled={isSearching}
              ariaLabel="排序方式"
              className="sort-template-select"
            />
          </div>
        </div>

        <div className="search-wrapper library-search-wrapper">
          <div className="search-bar">
            <Search className="search-icon" />
            <input
              className="search-input"
              value={searchTerm}
              onChange={(event) => setSearchTerm(event.target.value)}
              placeholder="搜索影视"
            />
            <button
              type="button"
              className={`search-clear${searchTerm ? " visible" : ""}`}
              onClick={() => setSearchTerm("")}
              aria-label="清空搜索"
            >
              <X />
            </button>
          </div>
        </div>

        <div className="library-filter-stack">
          <div className="filter-bar library-type-filter">
            {typeFilters.map((item) => (
              <span key={item.key} className="contents">
                <button
                  className={`filter-pill${activeType === item.key ? " active" : ""}`}
                  disabled={isSearching}
                  onClick={() => {
                    setActiveType(item.key)
                    navigate(`/library/${item.key}`, { replace: true })
                  }}
                >
                  {item.label}
                </button>
              </span>
            ))}
          </div>

          <div className="filter-bar genre-filter">
            {genreFilters.map((genre) => (
              <span key={genre} className="contents">
                <button className={`filter-pill${activeGenre === genre ? " active" : ""}`} onClick={() => setActiveGenre(genre)}>
                  {genre}
                </button>
              </span>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-8 w-8 animate-spin text-[var(--accent)]" />
          </div>
        ) : items.length > 0 ? (
          <div className="poster-grid">
            {items.map((item: MediaItem) => (
              <PosterCard key={item.id} item={item} showRuntime />
            ))}
          </div>
        ) : (
          <div className="empty-state">
            <Search />
            <h3>{isSearching ? `没有找到“${debouncedSearch}”` : "没有找到匹配的影片"}</h3>
            <p>{isSearching ? "试试更短的关键词，或清空搜索回到媒体库。" : "换一个分类或排序方式再试试。"}</p>
          </div>
        )}
      </div>
    </section>
  )
}
