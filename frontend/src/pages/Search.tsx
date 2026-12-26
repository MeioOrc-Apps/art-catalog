import { useState, useCallback, useRef, useEffect } from 'react'
import {
  useQuery,
  useMutation,
  useQueryClient,
  useInfiniteQuery,
} from '@tanstack/react-query'
import {
  searchArtworks,
  listArtists,
  getArtist,
  createArtist,
  deleteArtist,
  deleteArtwork,
  uploadArtwork,
  togglePinArtwork,
  listCollections,
  createCollection,
  addToCollection,
  removeFromCollection,
} from '@/api/artworks'
import Gallery from '@/components/Gallery'
import Lightbox from '@/components/Lightbox'
import Skeleton from '@/components/Skeleton'
import CollectionModal from '@/components/CollectionModal'
import type { Artwork, ArtistSummary, ArtistPaginated } from '@/types/artwork'
import {
  SearchIcon,
  RefreshCw,
  Upload,
  AlertCircle,
  AlertTriangle,
  LogOut,
  Plus,
  FolderOpen,
  ShieldAlert,
  ArrowLeft,
  Compass,
  X,
  Clock,
  Trash2,
} from 'lucide-react'
import { useLogout } from '@/hooks/useAuth'
import { useRecentSearches } from '@/hooks/useRecentSearches'
import { useGalleryQuality } from '@/hooks/useGalleryQuality'
import { useAuthStore } from '@/stores/authStore'
import { Link, useSearchParams } from 'react-router-dom'
import ConfirmDialog from '@/components/ConfirmDialog'
import Toast from '@/components/Toast'

/* ── Prompt dialog ── */
function PromptDialog({
  open,
  title,
  placeholder,
  confirmLabel,
  onConfirm,
  onCancel,
}: {
  open: boolean
  title: string
  placeholder: string
  confirmLabel: string
  onConfirm: (value: string) => void
  onCancel: () => void
}) {
  const [value, setValue] = useState('')

  useEffect(() => {
    if (open) setValue('')
  }, [open])

  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-[400] flex items-center justify-center bg-background/80 backdrop-blur-sm"
      onClick={onCancel}
    >
      <div
        className="bg-card border border-border rounded-sm p-6 max-w-md w-full mx-4 shadow-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="font-display font-semibold text-lg text-foreground mb-4">
          {title}
        </h3>
        <input
          type="text"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder={placeholder}
          className="w-full px-3 py-2 text-base rounded-sm border border-border bg-background text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-accent focus:border-accent mb-6"
          autoFocus
          onKeyDown={(e) => {
            if (e.key === 'Enter' && value.trim()) {
              onConfirm(value.trim())
            } else if (e.key === 'Escape') {
              onCancel()
            }
          }}
        />
        <div className="flex justify-end gap-3">
          <button
            type="button"
            className="px-4 py-2 rounded-sm text-sm font-medium text-muted-foreground hover:text-foreground transition-colors"
            onClick={onCancel}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="px-4 py-2 rounded-sm text-sm font-medium bg-accent text-accent-foreground hover:brightness-110 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
            onClick={() => onConfirm(value.trim())}
            disabled={!value.trim()}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ── Main page ── */

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const activeSlug = searchParams.get('artist')

  const setActiveSlug = useCallback(
    (slug: string | null) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          if (slug) {
            next.set('artist', slug)
          } else {
            next.delete('artist')
          }
          return next
        },
        { replace: false }
      )
    },
    [setSearchParams]
  )

  const [query, setQuery] = useState('')
  const [searchLimit, setSearchLimit] = useState(30)
  const [lightboxIndex, setLightboxIndex] = useState<number | null>(null)
  const [submittedArtist, setSubmittedArtist] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<{
    slug: string
    name: string
    count: number
  } | null>(null)
  const [deleteArtworkTarget, setDeleteArtworkTarget] = useState<Artwork | null>(null)
  const [collectionTarget, setCollectionTarget] = useState<Artwork | null>(null)
  const [dedupSuggestion, setDedupSuggestion] = useState<{
    artist: string
    suggestions: string[]
  } | null>(null)
  const [pendingSearch, setPendingSearch] = useState<string | null>(null)
  const [isPromptOpen, setIsPromptOpen] = useState(false)
  const [isMobileSearchOpen, setIsMobileSearchOpen] = useState(false)
  const [artistSort, setArtistSort] = useState<'recent' | 'alphabetical'>('recent')
  const [errorAlert, setErrorAlert] = useState<string | null>(null)
  const [toastMessage, setToastMessage] = useState<string | null>(null)

  const queryClient = useQueryClient()
  const logout = useLogout()
  const { user } = useAuthStore()
  const loadMoreRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const prevSyncStatusRef = useRef<string | undefined>(undefined)
  const { recents, addSearch, removeSearch } = useRecentSearches()
  const { quality, toggleQuality } = useGalleryQuality()

  const { data: artistsList = [] } = useQuery({
    queryKey: ['artists'],
    queryFn: listArtists,
    refetchInterval: (q) => {
      const data = q.state.data as ArtistSummary[] | undefined
      return data?.some((a) => a.sync_status === 'processing') ? 2000 : false
    },
  })

  const searchMutation = useMutation({
    mutationFn: (vars: { artist: string; refresh?: boolean; limit?: number }) =>
      searchArtworks({ artist: vars.artist, refresh: vars.refresh, limit: vars.limit }),
    onSuccess: (res) => {
      if (!res.matched) {
        setDedupSuggestion({
          artist: res.suggestion || res.suggestions[0] || '',
          suggestions: res.suggestions,
        })
        return
      }
      setDedupSuggestion(null)
      addSearch(res.artist!.canonical_name)
      queryClient.invalidateQueries({ queryKey: ['artists'] })
      queryClient.removeQueries({ queryKey: ['artist-pages', res.artist!.slug] })
      setActiveSlug(res.artist!.slug)
      setSubmittedArtist(res.artist!.canonical_name)
    },
  })

  const createArtistMutation = useMutation({
    mutationFn: (name: string) => createArtist(name),
    onSuccess: (artist) => {
      queryClient.invalidateQueries({ queryKey: ['artists'] })
      setActiveSlug(artist.slug)
      setSubmittedArtist(artist.canonical_name)
      setQuery('')
      setToastMessage(`Artista "${artist.canonical_name}" criado`)
    },
    onError: (error) => {
      setErrorAlert('Erro ao criar artista: ' + (error as Error).message)
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (slug: string) => deleteArtist(slug),
    onSuccess: (_, slug) => {
      queryClient.invalidateQueries({ queryKey: ['artists'] })
      if (activeSlug === slug) {
        setActiveSlug(null)
        setSubmittedArtist(null)
        queryClient.removeQueries({ queryKey: ['artist-pages', slug] })
      }
      setDeleteTarget(null)
      setToastMessage('Artista excluído')
    },
    onError: (error) => {
      setErrorAlert('Erro ao excluir artista: ' + (error as Error).message)
    },
  })

  const deleteArtworkMutation = useMutation({
    mutationFn: (id: string) => deleteArtwork(id),
    onSuccess: () => {
      if (activeSlug) {
        queryClient.invalidateQueries({ queryKey: ['artist-pages', activeSlug] })
        queryClient.invalidateQueries({ queryKey: ['artists'] })
      }
      setToastMessage('Obra removida')
    },
    onError: (error) => {
      setErrorAlert('Erro ao deletar imagem: ' + (error as Error).message)
    },
  })

  const togglePinMutation = useMutation({
    mutationFn: (id: string) => togglePinArtwork(id),
    onSuccess: (artwork) => {
      if (activeSlug) {
        queryClient.invalidateQueries({ queryKey: ['artist-pages', activeSlug] })
        queryClient.invalidateQueries({ queryKey: ['artists'] })
      }
      setToastMessage(artwork.is_pinned ? 'Obra fixada no topo' : 'Obra desafixada')
    },
  })

  const uploadMutation = useMutation({
    mutationFn: ({ slug, files }: { slug: string; files: File[] }) => uploadArtwork(slug, files),
    onSuccess: (_, { slug, files }) => {
      queryClient.invalidateQueries({ queryKey: ['artist-pages', slug] })
      queryClient.invalidateQueries({ queryKey: ['artists'] })
      setToastMessage(
        files.length === 1
          ? 'Imagem enviada com sucesso'
          : `${files.length} imagens enviadas com sucesso`
      )
    },
    onError: (error) => {
      setErrorAlert('Erro ao fazer upload da imagem: ' + (error as Error).message)
    },
  })

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || [])
    if (files.length > 0 && activeSlug) {
      uploadMutation.mutate({ slug: activeSlug, files })
    }
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }

  const { data: collections = [] } = useQuery({
    queryKey: ['collections'],
    queryFn: listCollections,
    staleTime: 60_000,
  })

  const addColMutation = useMutation({
    mutationFn: (vars: { colId: string; artworkId: string }) =>
      addToCollection(vars.colId, vars.artworkId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      setCollectionTarget(null)
      setToastMessage('Obra adicionada à coleção')
    },
    onError: (error) => {
      setErrorAlert('Erro ao adicionar à coleção: ' + (error as Error).message)
    },
  })

  const removeColMutation = useMutation({
    mutationFn: (vars: { colId: string; artworkId: string }) =>
      removeFromCollection(vars.colId, vars.artworkId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      setCollectionTarget(null)
      setToastMessage('Obra removida da coleção')
    },
    onError: (error) => {
      setErrorAlert('Erro ao remover da coleção: ' + (error as Error).message)
    },
  })

  const createColMutation = useMutation({
    mutationFn: (name: string) => createCollection(name),
    onSuccess: (col) => {
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      if (collectionTarget) {
        addColMutation.mutate({ colId: col.id, artworkId: collectionTarget.id })
      }
    },
    onError: (error) => {
      setErrorAlert('Erro ao criar coleção: ' + (error as Error).message)
    },
  })

  const pagesQuery = useInfiniteQuery({
    queryKey: ['artist-pages', activeSlug],
    queryFn: ({ pageParam }) => getArtist(activeSlug!, pageParam ?? 0),
    initialPageParam: 0 as number,
    getNextPageParam: (lastPage) => {
      const nextOffset = lastPage.offset + lastPage.limit
      return nextOffset < lastPage.total ? nextOffset / lastPage.limit : undefined
    },
    enabled: !!activeSlug,
    refetchInterval: (q) => {
      const data = q.state.data as { pages: ArtistPaginated[] } | undefined
      const firstPage = data?.pages?.[0]
      return firstPage?.sync_status === 'processing' ? 2000 : false
    },
  })

  const { hasNextPage, isFetchingNextPage, fetchNextPage } = pagesQuery
  useEffect(() => {
    const el = loadMoreRef.current
    if (!el) return
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && hasNextPage && !isFetchingNextPage) {
          fetchNextPage()
        }
      },
      { rootMargin: '200px' }
    )
    obs.observe(el)
    return () => obs.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  // Evita vazamento de estado: só usa searchMutation.data.artist se pertencer ao activeSlug
  const matchingSearchArtist =
    activeSlug && searchMutation.data?.artist?.slug === activeSlug
      ? searchMutation.data.artist
      : undefined
  const firstPage = pagesQuery.data?.pages?.[0]
  const listMatch = activeSlug ? artistsList.find((a) => a.slug === activeSlug) : undefined
  const currentArtist = firstPage ?? listMatch ?? matchingSearchArtist

  useEffect(() => {
    if (currentArtist?.canonical_name) {
      setSubmittedArtist(currentArtist.canonical_name)
    }
  }, [currentArtist?.canonical_name])

  useEffect(() => {
    prevSyncStatusRef.current = undefined
  }, [activeSlug])

  useEffect(() => {
    const status = firstPage?.sync_status
    if (prevSyncStatusRef.current === 'processing' && status === 'ready') {
      const name = firstPage?.canonical_name ?? submittedArtist ?? ''
      const total = firstPage?.total ?? 0
      setToastMessage(
        total > 0
          ? `"${name}" — ${total} obra${total !== 1 ? 's' : ''} encontrada${total !== 1 ? 's' : ''}`
          : `"${name}" — nenhuma obra encontrada`
      )
    } else if (prevSyncStatusRef.current === 'processing' && status === 'error') {
      const name = firstPage?.canonical_name ?? submittedArtist ?? ''
      setToastMessage(`Erro ao buscar "${name}"`)
    }
    prevSyncStatusRef.current = status
  }, [firstPage, submittedArtist])

  const allArtworks: Artwork[] = pagesQuery.data?.pages.flatMap((p) => p.artworks) ?? []
  const displayWorks = activeSlug
    ? allArtworks.length > 0
      ? allArtworks
      : (matchingSearchArtist?.artworks ?? [])
    : []
  const displayName =
    currentArtist?.canonical_name ??
    (activeSlug ? submittedArtist ?? activeSlug : null)
  const displayTotal = activeSlug
    ? (firstPage?.total ?? displayWorks.length)
    : 0

  const isProcessing =
    searchMutation.isPending ||
    (!!activeSlug &&
      (firstPage?.sync_status === 'processing' ||
        listMatch?.sync_status === 'processing' ||
        matchingSearchArtist?.sync_status === 'processing'))

  const syncError =
    currentArtist?.sync_status === 'error'
      ? (currentArtist.sync_error || 'Não foi possível buscar obras para este artista.')
      : null

  const hasResults = displayWorks.length > 0

  const handleGoHome = useCallback(() => {
    setActiveSlug(null)
    setSubmittedArtist(null)
    setQuery('')
    setDedupSuggestion(null)
    setPendingSearch(null)
    queryClient.removeQueries({ queryKey: ['artist-pages'] })
    searchMutation.reset()
  }, [queryClient, searchMutation, setActiveSlug])

  const handleSubmit = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault()
      const trimmed = query.trim()
      if (!trimmed || searchMutation.isPending) return
      setPendingSearch(trimmed)
      searchMutation.mutate({ artist: trimmed, limit: searchLimit })
    },
    [query, searchMutation, searchLimit]
  )

  const handleArtistClick = useCallback(
    (slug: string, name?: string) => {
      searchMutation.reset()
      setActiveSlug(slug)
      setSubmittedArtist(name || slug)
      setDedupSuggestion(null)
    },
    [searchMutation, setActiveSlug]
  )

  const handleLightboxOpen = useCallback((_artwork: Artwork, index: number) => {
    setLightboxIndex(index)
  }, [])
  const handleLightboxClose = useCallback(() => setLightboxIndex(null), [])
  const handleLightboxNavigate = useCallback((newIndex: number) => {
    setLightboxIndex(newIndex)
  }, [])
  const handleAddToCollection = useCallback(
    (artwork: Artwork) => {
      setCollectionTarget(artwork)
      handleLightboxClose()
    },
    [handleLightboxClose]
  )

  const handleRefresh = useCallback(() => {
    const targetName = currentArtist?.canonical_name ?? submittedArtist
    if (!targetName || isProcessing) return
    queryClient.removeQueries({ queryKey: ['artist-pages', activeSlug] })
    searchMutation.mutate({ artist: targetName, refresh: true, limit: searchLimit })
  }, [currentArtist?.canonical_name, submittedArtist, activeSlug, searchMutation, queryClient, isProcessing, searchLimit])

  const handleDedupAccept = useCallback(() => {
    if (!dedupSuggestion?.artist) return
    const accepted = dedupSuggestion.artist
    setDedupSuggestion(null)
    setQuery(accepted)
    setPendingSearch(accepted)
    searchMutation.mutate({ artist: accepted, limit: searchLimit })
  }, [dedupSuggestion, searchMutation, searchLimit])

  const handleDedupForceCreate = useCallback(() => {
    const target = pendingSearch || query.trim()
    if (!target) return
    setDedupSuggestion(null)
    searchMutation.mutate({ artist: target, refresh: true, limit: searchLimit })
    setPendingSearch(null)
  }, [pendingSearch, query, searchMutation, searchLimit])

  const handleRetrySearchError = useCallback(() => {
    const target = pendingSearch || submittedArtist || query.trim()
    if (!target) return
    searchMutation.mutate({ artist: target, limit: searchLimit })
  }, [pendingSearch, submittedArtist, query, searchMutation, searchLimit])

  const showHome = !activeSlug && !searchMutation.isPending && !searchMutation.isError && !dedupSuggestion

  return (
    <div className="min-h-[100dvh] bg-background flex flex-col">
      <header className="sticky top-0 z-50 bg-background/80 backdrop-blur-md border-b border-border/40">
        {isMobileSearchOpen ? (
          <div className="flex items-center h-14 gap-2 px-4 max-w-full mx-auto sm:hidden">
            <button
              type="button"
              onClick={() => setIsMobileSearchOpen(false)}
              className="p-2 -ml-2 text-muted-foreground hover:text-foreground transition-colors"
              aria-label="Voltar"
            >
              <ArrowLeft size={20} />
            </button>
            <form
              onSubmit={(e) => {
                handleSubmit(e)
                setIsMobileSearchOpen(false)
              }}
              className="flex-1 flex items-center gap-2"
            >
              <div className="relative flex-1">
                <SearchIcon size={16} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
                <input
                  autoFocus
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Buscar artista…"
                  className="w-full h-10 pl-8 pr-3 text-base rounded-sm border border-border bg-card text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-accent focus:border-accent"
                  disabled={searchMutation.isPending}
                />
              </div>
              <button
                type="submit"
                disabled={!query.trim() || searchMutation.isPending}
                className="shrink-0 h-10 px-3 flex items-center justify-center rounded-sm bg-accent text-accent-foreground hover:brightness-110 active:translate-y-px disabled:opacity-30 disabled:cursor-not-allowed transition-all"
                aria-label="Buscar"
              >
                <SearchIcon size={16} />
              </button>
            </form>
          </div>
        ) : (
          <div className="flex items-center h-14 gap-2 sm:gap-4 px-4 max-w-full mx-auto">
            <button
              type="button"
              onClick={handleGoHome}
              className="font-display italic font-bold text-2xl tracking-tighter bg-gradient-to-r from-accent via-accent-gold to-accent-terracotta bg-clip-text text-transparent shrink-0 hover:opacity-80 transition-opacity"
            >
              Art Catalog
            </button>

            <form onSubmit={handleSubmit} className="hidden sm:flex flex-1 items-center gap-2 max-w-md ml-auto">
              <div className="relative flex-1">
                <SearchIcon size={16} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Buscar artista…"
                  className="w-full h-10 pl-8 pr-3 text-base rounded-sm border border-border bg-card text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-accent focus:border-accent"
                  disabled={searchMutation.isPending}
                />
              </div>
              <button
                type="submit"
                disabled={!query.trim() || searchMutation.isPending}
                className="shrink-0 h-10 px-3 flex items-center justify-center rounded-sm bg-accent text-accent-foreground hover:brightness-110 active:translate-y-px disabled:opacity-30 disabled:cursor-not-allowed transition-all"
                aria-label="Buscar"
              >
                <SearchIcon size={16} />
              </button>
            </form>

            <div className="flex items-center gap-1 shrink-0 ml-auto sm:ml-0">
              <button
                type="button"
                onClick={() => setIsMobileSearchOpen(true)}
                className="sm:hidden p-2 text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Buscar"
              >
                <SearchIcon size={20} />
              </button>

              <button
                type="button"
                onClick={() => setIsPromptOpen(true)}
                disabled={createArtistMutation.isPending}
                className="hidden sm:flex items-center gap-1.5 px-3 h-10 rounded-sm bg-accent/10 text-accent hover:bg-accent/20 transition-colors text-sm font-medium mr-2"
              >
                <Plus size={16} />
                {createArtistMutation.isPending ? 'Criando...' : 'Novo Artista'}
              </button>
              <button
                type="button"
                onClick={() => setIsPromptOpen(true)}
                disabled={createArtistMutation.isPending}
                className="sm:hidden p-2 text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Novo Artista"
              >
                <Plus size={20} />
              </button>

              <Link
                to="/explore"
                className="p-2 text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Explorar"
              >
                <Compass size={18} />
              </Link>
              <Link
                to="/collections"
                className="p-2 text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Coleções"
              >
                <FolderOpen size={18} />
              </Link>
              {user?.role === 'admin' && (
                <Link
                  to="/admin"
                  className="p-2 text-muted-foreground hover:text-foreground transition-colors"
                  aria-label="Administração"
                >
                  <ShieldAlert size={18} />
                </Link>
              )}
              <button
                type="button"
                onClick={logout}
                className="p-2 text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Sair"
              >
                <LogOut size={18} />
              </button>
            </div>
          </div>
        )}
      </header>

      <main className="flex-1 flex flex-col">
        <input
          type="file"
          accept="image/jpeg,image/png,image/webp,image/gif"
          multiple
          className="hidden"
          ref={fileInputRef}
          onChange={handleFileUpload}
        />

        {dedupSuggestion && (
          <div className="px-4 py-3 border-b border-border bg-card/30">
            <p className="text-base text-muted-foreground mb-2">
              Você quis dizer{' '}
              <strong className="text-foreground">
                {dedupSuggestion.artist || dedupSuggestion.suggestions[0]}
              </strong>?
            </p>
            <div className="flex gap-2 flex-wrap">
              <button
                type="button"
                className="px-3 py-1.5 rounded-sm text-base font-medium bg-accent text-accent-foreground hover:brightness-110 transition-all"
                onClick={handleDedupAccept}
              >
                Sim, usar esse
              </button>
              <button
                type="button"
                className="px-3 py-1.5 rounded-sm text-base text-muted-foreground hover:text-foreground hover:bg-card transition-colors"
                onClick={handleDedupForceCreate}
              >
                Não, criar novo &quot;{(pendingSearch || query).trim()}&quot;
              </button>
            </div>
          </div>
        )}

        {searchMutation.isError && (
          <div className="flex-1 flex items-center justify-center px-4 py-12">
            <div className="text-center max-w-md">
              <AlertCircle size={40} className="mx-auto mb-3 text-destructive opacity-70" />
              <p className="text-base text-muted-foreground mb-3">
                Não foi possível buscar as obras. Tente novamente.
              </p>
              <button
                type="button"
                className="px-4 py-2 rounded-sm bg-accent text-accent-foreground text-base font-medium hover:brightness-110 transition-all"
                onClick={handleRetrySearchError}
              >
                Tentar novamente
              </button>
            </div>
          </div>
        )}

        {activeSlug && !searchMutation.isError && (
          <div className="flex-1 flex flex-col">
            {/* Toolbar sempre visível na visão do artista (mesmo com 0 obras ou erro) */}
            <div className="sticky top-14 z-40 bg-background/95 backdrop-blur-sm flex items-center justify-between px-4 py-2 border-b border-border flex-wrap gap-2">
              <div className="flex items-center gap-2 flex-wrap min-w-0">
                <button
                  type="button"
                  onClick={handleGoHome}
                  className="p-1 -ml-1 text-muted-foreground hover:text-foreground transition-colors"
                  aria-label="Voltar para o acervo"
                  title="Voltar para o acervo"
                >
                  <ArrowLeft size={18} />
                </button>
                <h2 className="font-display font-semibold text-lg text-foreground truncate">
                  {displayName}
                </h2>
                <span className="text-sm text-muted-foreground font-mono tabular-nums">
                  {displayTotal} obra{displayTotal !== 1 ? 's' : ''}
                </span>
                {isProcessing && (
                  <span className="flex items-center gap-1.5 text-sm text-accent font-medium px-2.5 py-0.5 rounded-sm bg-accent/10 border border-accent/20">
                    <RefreshCw size={13} className="animate-spin shrink-0" />
                    Buscando…
                  </span>
                )}
                {!isProcessing && syncError && (
                  <span className="flex items-center gap-1.5 text-xs text-destructive font-medium px-2 py-0.5 rounded-sm bg-destructive/10 border border-destructive/20">
                    <AlertTriangle size={12} className="shrink-0" />
                    Erro na busca
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded-sm text-sm text-destructive hover:bg-destructive/10 transition-colors"
                  onClick={() => {
                    setDeleteTarget({
                      slug: activeSlug,
                      name: displayName || activeSlug,
                      count: displayTotal,
                    })
                  }}
                  title="Excluir Artista"
                >
                  <Trash2 size={14} />
                  <span className="hidden sm:inline">Excluir Artista</span>
                </button>
                <button
                  type="button"
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded-sm text-sm text-foreground hover:text-accent hover:bg-card transition-colors"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={uploadMutation.isPending}
                  title="Formatos suportados: JPG, PNG, WEBP, GIF"
                >
                  <Upload size={14} />
                  {uploadMutation.isPending ? 'Enviando...' : 'Upload'}
                </button>
                <div className="flex items-center gap-1.5">
                  <div className="flex flex-col items-center" title="Quantidade de imagens a buscar">
                    <input
                      type="range"
                      min={10}
                      max={200}
                      step={10}
                      value={searchLimit}
                      onChange={(e) => setSearchLimit(Number(e.target.value))}
                      className="w-16 accent-[var(--color-accent)] cursor-pointer"
                      aria-label="Limite de imagens"
                    />
                    <span className="text-[10px] text-muted-foreground leading-none tabular-nums">
                      {searchLimit} imgs
                    </span>
                  </div>
                  <button
                    type="button"
                    className="flex items-center gap-1.5 px-2.5 py-1 rounded-sm text-sm text-foreground hover:text-accent hover:bg-card transition-colors disabled:opacity-40"
                    onClick={handleRefresh}
                    disabled={isProcessing}
                  >
                    <RefreshCw size={14} className={isProcessing ? 'animate-spin' : ''} />
                    Atualizar
                  </button>
                  <button
                    type="button"
                    onClick={toggleQuality}
                    className={`flex items-center px-2.5 py-1 rounded-sm text-sm font-mono font-medium transition-colors ${
                      quality === 'large'
                        ? 'text-accent bg-accent/10'
                        : 'text-muted-foreground hover:text-foreground hover:bg-card'
                    }`}
                    title={quality === 'large' ? 'Qualidade alta (clique para SD)' : 'Qualidade baixa (clique para HD)'}
                  >
                    {quality === 'large' ? 'HD' : 'SD'}
                  </button>
                </div>
              </div>
            </div>

            {syncError && !isProcessing && (
              <div className="mx-3 md:mx-4 mt-3 p-3 rounded-sm border border-destructive/30 bg-destructive/10 flex items-center justify-between gap-3 flex-wrap">
                <div className="flex items-start gap-2 text-sm text-foreground">
                  <AlertCircle size={18} className="text-destructive shrink-0 mt-0.5" />
                  <p>{syncError}</p>
                </div>
                <button
                  type="button"
                  onClick={handleRefresh}
                  className="px-3 py-1.5 rounded-sm bg-accent text-accent-foreground text-sm font-medium hover:brightness-110 transition-all shrink-0"
                >
                  Tentar novamente
                </button>
              </div>
            )}

            {isProcessing && !hasResults && (
              <div className="max-w-full px-4 py-6">
                <div className="flex flex-col items-center justify-center mb-8 mt-4">
                  <div className="flex items-center gap-3 text-accent mb-2">
                    <RefreshCw size={20} className="animate-spin" />
                    <span className="text-lg font-display font-medium">Buscando obras…</span>
                  </div>
                  <p className="text-sm text-muted-foreground text-center">
                    Isso pode levar alguns segundos dependendo da quantidade de imagens.
                  </p>
                </div>
                <Skeleton count={8} />
              </div>
            )}

            {hasResults && (
              <div className="flex-1 p-3 md:p-4">
                <Gallery artworks={displayWorks} onArtworkClick={handleLightboxOpen} quality={quality} />
                {pagesQuery.hasNextPage && (
                  <div ref={loadMoreRef} className="h-12 flex items-center justify-center">
                    {pagesQuery.isFetchingNextPage && (
                      <span className="text-sm text-muted-foreground">Carregando…</span>
                    )}
                  </div>
                )}
              </div>
            )}

            {!hasResults && !isProcessing && (
              <div className="flex-1 flex flex-col items-center justify-center px-4 py-16 gap-4">
                <p className="text-base text-muted-foreground text-center">
                  Nenhuma obra encontrada para este artista.
                </p>
                <div className="flex items-center gap-2 flex-wrap justify-center">
                  <button
                    type="button"
                    className="flex items-center gap-2 px-4 py-2 rounded-sm border border-border text-foreground hover:bg-card transition-colors"
                    onClick={handleRefresh}
                  >
                    <RefreshCw size={16} />
                    Tentar novamente
                  </button>
                  <button
                    type="button"
                    className="flex items-center gap-2 px-4 py-2 rounded-sm bg-accent text-accent-foreground hover:brightness-110 transition-all"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploadMutation.isPending}
                    title="Formatos suportados: JPG, PNG, WEBP, GIF"
                  >
                    <Upload size={16} />
                    {uploadMutation.isPending ? 'Enviando...' : 'Fazer Upload Manual'}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {searchMutation.isPending && !activeSlug && (
          <div className="max-w-full px-4 py-6">
            <div className="flex flex-col items-center justify-center mb-8 mt-4">
              <div className="flex items-center gap-3 text-accent mb-2">
                <RefreshCw size={20} className="animate-spin" />
                <span className="text-lg font-display font-medium">Buscando obras…</span>
              </div>
              <p className="text-sm text-muted-foreground">
                Isso pode levar alguns segundos dependendo da quantidade de imagens.
              </p>
            </div>
            <Skeleton count={8} />
          </div>
        )}

        {showHome && (
          <div className="flex-1 flex flex-col px-4 py-4 max-w-6xl mx-auto w-full">
            {artistsList.length > 0 ? (
              <>
                <div className="flex items-center justify-between gap-3 mb-4 flex-wrap">
                  <div className="flex items-center gap-2 flex-wrap">
                    {recents.length > 0 && (
                      <>
                        <Clock size={13} className="text-muted-foreground shrink-0" aria-label="Pesquisas recentes" />
                        {recents.map((r) => (
                          <span
                            key={r}
                            className="flex items-center gap-1 pl-3 pr-1 py-0.5 rounded-full bg-card border border-border/50 text-xs text-foreground"
                          >
                            <button
                              type="button"
                              className="hover:text-accent transition-colors"
                              onClick={() => {
                                setQuery(r)
                                setPendingSearch(r)
                                searchMutation.mutate({ artist: r, limit: searchLimit })
                              }}
                            >
                              {r}
                            </button>
                            <button
                              type="button"
                              className="p-0.5 text-muted-foreground hover:text-foreground transition-colors"
                              onClick={() => removeSearch(r)}
                              aria-label={`Remover ${r}`}
                            >
                              <X size={11} />
                            </button>
                          </span>
                        ))}
                      </>
                    )}
                  </div>
                  <div className="flex items-center text-[11px] text-muted-foreground bg-card/40 backdrop-blur-sm p-0.5 rounded-sm border border-border/30 shadow-sm ml-auto">
                    <button
                      type="button"
                      onClick={() => setArtistSort('recent')}
                      className={`px-2 py-0.5 rounded-sm transition-colors ${
                        artistSort === 'recent'
                          ? 'bg-background text-foreground shadow-sm'
                          : 'hover:text-foreground'
                      }`}
                    >
                      Recentes
                    </button>
                    <button
                      type="button"
                      onClick={() => setArtistSort('alphabetical')}
                      className={`px-2 py-0.5 rounded-sm transition-colors ${
                        artistSort === 'alphabetical'
                          ? 'bg-background text-foreground shadow-sm'
                          : 'hover:text-foreground'
                      }`}
                    >
                      A-Z
                    </button>
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
                  {[...artistsList]
                    .sort((a, b) => {
                      if (artistSort === 'alphabetical') {
                        return a.canonical_name.localeCompare(b.canonical_name)
                      }
                      return 0
                    })
                    .map((artist) => {
                      const previews = artist.artworks?.slice(0, 4) || []
                      const count = artist.artworks?.length || 0
                      return (
                        <button
                          key={artist.slug}
                          type="button"
                          onClick={() => handleArtistClick(artist.slug, artist.canonical_name)}
                          className="group text-left bg-card/30 border border-border/30 rounded-sm overflow-hidden hover:bg-card/60 transition-colors relative"
                        >
                          <div className="aspect-[4/3] p-2 grid grid-cols-2 gap-1 bg-background/50">
                            {previews.map((art) => (
                              <div key={art.id} className="relative overflow-hidden rounded-[2px] bg-card">
                                <img
                                  src={`/images/${art.image_thumb}`}
                                  alt=""
                                  loading="lazy"
                                  className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                                />
                              </div>
                            ))}
                            {previews.length === 0 && (
                              <div className="col-span-2 row-span-2 flex items-center justify-center text-muted-foreground/40 text-sm">
                                {artist.sync_status === 'processing'
                                  ? 'Buscando…'
                                  : artist.sync_status === 'error'
                                    ? 'Erro na busca'
                                    : 'Sem imagens'}
                              </div>
                            )}
                          </div>
                          <div className="p-3 border-t border-border/30">
                            <h3 className="font-display font-semibold text-lg text-foreground truncate flex items-center gap-2">
                              {artist.sync_status === 'processing' && (
                                <RefreshCw size={12} className="animate-spin text-accent shrink-0" />
                              )}
                              {artist.sync_status === 'error' && (
                                <AlertTriangle size={14} className="text-destructive shrink-0" />
                              )}
                              <span className="truncate">{artist.canonical_name}</span>
                            </h3>
                            <p className="text-sm text-muted-foreground mt-0.5">
                              {count} obra{count !== 1 ? 's' : ''}
                            </p>
                          </div>
                        </button>
                      )
                    })}
                </div>
              </>
            ) : (
              <div className="flex-1 flex flex-col items-center justify-center mt-12">
                <div className="w-20 h-20 mb-6 rounded-full bg-card/50 flex items-center justify-center border border-border/20">
                  <SearchIcon size={28} className="text-muted-foreground/50" />
                </div>
                <h2 className="text-2xl font-display font-semibold text-foreground mb-2 text-center">
                  Seu catálogo de referências
                </h2>
                <p className="text-base text-muted-foreground text-center max-w-md mb-6">
                  Busque pelo nome de um artista para baixar suas obras e criar sua galeria pessoal.
                </p>
                <form onSubmit={handleSubmit} className="w-full max-w-md flex items-center gap-2">
                  <div className="relative flex-1">
                    <SearchIcon size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                    <input
                      type="text"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Ex: Egon Schiele, Ludovic Dubois…"
                      className="w-full h-11 pl-9 pr-3 text-base rounded-sm border border-border bg-card text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-accent focus:border-accent"
                      disabled={searchMutation.isPending}
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={!query.trim() || searchMutation.isPending}
                    className="shrink-0 h-11 px-4 rounded-sm bg-accent text-accent-foreground text-sm font-medium hover:brightness-110 disabled:opacity-40 transition-all"
                  >
                    Buscar
                  </button>
                </form>
                {recents.length > 0 && (
                  <div className="mt-6 flex flex-col items-center gap-2">
                    <Clock size={14} className="text-muted-foreground" aria-label="Pesquisas recentes" />
                    <div className="flex flex-wrap justify-center gap-2">
                      {recents.map((r) => (
                        <span
                          key={r}
                          className="flex items-center gap-1 pl-3 pr-1 py-1 rounded-full bg-card border border-border/50 text-sm text-foreground"
                        >
                          <button
                            type="button"
                            className="hover:text-accent transition-colors"
                            onClick={() => {
                              setQuery(r)
                              setPendingSearch(r)
                              searchMutation.mutate({ artist: r, limit: searchLimit })
                            }}
                          >
                            {r}
                          </button>
                          <button
                            type="button"
                            className="p-0.5 text-muted-foreground hover:text-foreground transition-colors"
                            onClick={() => removeSearch(r)}
                            aria-label={`Remover ${r}`}
                          >
                            <X size={12} />
                          </button>
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </main>

      <Lightbox
        open={lightboxIndex !== null}
        artworks={displayWorks}
        index={lightboxIndex ?? 0}
        onClose={handleLightboxClose}
        onNavigate={handleLightboxNavigate}
        onAddToCollection={handleAddToCollection}
        onDelete={(artwork) => setDeleteArtworkTarget(artwork)}
        onTogglePin={(artwork) => togglePinMutation.mutate(artwork.id)}
      />

      <ConfirmDialog
        open={deleteArtworkTarget !== null}
        title="Deletar imagem?"
        message="Esta imagem será removida permanentemente do acervo deste artista."
        confirmLabel="Deletar"
        onConfirm={() => {
          if (deleteArtworkTarget) {
            deleteArtworkMutation.mutate(deleteArtworkTarget.id)
            setDeleteArtworkTarget(null)
            handleLightboxClose()
          }
        }}
        onCancel={() => setDeleteArtworkTarget(null)}
      />

      <CollectionModal
        artwork={collectionTarget}
        collections={collections}
        onClose={() => setCollectionTarget(null)}
        onAdd={(colId, artworkId) => addColMutation.mutate({ colId, artworkId })}
        onRemove={(colId, artworkId) => removeColMutation.mutate({ colId, artworkId })}
        onCreate={(name) => createColMutation.mutate(name)}
        isCreating={createColMutation.isPending}
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        title={`Excluir ${deleteTarget?.name}?`}
        message={`${deleteTarget?.name} e suas ${deleteTarget?.count} obras serão removidos permanentemente. Esta ação é irreversível.`}
        confirmLabel="Excluir"
        onConfirm={() => {
          if (deleteTarget) deleteMutation.mutate(deleteTarget.slug)
        }}
        onCancel={() => setDeleteTarget(null)}
      />

      <PromptDialog
        open={isPromptOpen}
        title="Novo Artista"
        placeholder="Nome do artista..."
        confirmLabel="Criar"
        onConfirm={(name) => {
          createArtistMutation.mutate(name)
          setIsPromptOpen(false)
        }}
        onCancel={() => setIsPromptOpen(false)}
      />

      <ConfirmDialog
        open={errorAlert !== null}
        title="Aviso"
        message={errorAlert || ''}
        confirmLabel="OK"
        variant="default"
        onConfirm={() => setErrorAlert(null)}
      />

      <Toast message={toastMessage} onDone={() => setToastMessage(null)} />
    </div>
  )
}
