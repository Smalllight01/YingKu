"use client"

import { Heart, Loader2 } from "lucide-react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@/lib/react-router-compat"
import { getFavoriteMedia } from "@/api/endpoints"
import PosterCard from "@/components/ui/PosterCard"

export default function FavoritesPage() {
  const { data: favorites, isLoading } = useQuery({
    queryKey: ["favorite-media"],
    queryFn: getFavoriteMedia,
  })

  return (
    <section className="template-section reveal">
      <div className="template-container">
        <div className="section-head">
          <h2>收藏</h2>
        </div>

        {isLoading ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-8 w-8 animate-spin text-[var(--accent)]" />
          </div>
        ) : favorites && favorites.length > 0 ? (
          <div className="poster-grid">
            {favorites.map((item) => (
              <PosterCard key={item.id} item={item} showRuntime />
            ))}
          </div>
        ) : (
          <div className="empty-state">
            <Heart />
            <h3>还没有收藏影片</h3>
            <p>在详情页点亮爱心后，影片会出现在这里。</p>
            <Link to="/library/all" className="btn-pill mt-6">浏览媒体库</Link>
          </div>
        )}
      </div>
    </section>
  )
}
