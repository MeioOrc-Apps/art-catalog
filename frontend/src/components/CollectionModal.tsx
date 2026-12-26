import { useEffect, useState } from 'react'
import { Bookmark, Plus } from 'lucide-react'
import type { Artwork, Collection } from '@/types/artwork'

interface CollectionModalProps {
  artwork: Artwork | null
  collections: Collection[]
  onClose: () => void
  onAdd: (collectionId: string, artworkId: string) => void
  onRemove: (collectionId: string, artworkId: string) => void
  onCreate: (name: string) => void
  isCreating?: boolean
}

export default function CollectionModal({
  artwork,
  collections,
  onClose,
  onAdd,
  onRemove,
  onCreate,
  isCreating = false,
}: CollectionModalProps) {
  const [newColName, setNewColName] = useState('')

  useEffect(() => {
    if (!artwork) return
    setNewColName('')
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [artwork, onClose])

  if (!artwork) return null

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault()
    const trimmed = newColName.trim()
    if (!trimmed || isCreating) return
    onCreate(trimmed)
    setNewColName('')
  }

  return (
    <div
      className="fixed inset-0 z-[400] flex items-center justify-center bg-background/80 backdrop-blur-sm"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Gerenciar coleções"
    >
      <div
        className="bg-card border border-border rounded-sm p-5 max-w-sm w-full mx-4 shadow-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="font-display font-semibold text-lg text-foreground mb-3">
          Gerenciar coleções
        </h3>
        {collections.length > 0 ? (
          <ul className="space-y-1 mb-3 max-h-48 overflow-y-auto">
            {collections.map((c) => {
              const isAlreadyIn = c.items.some((item) => item.artwork_id === artwork.id)
              return (
                <li key={c.id}>
                  <button
                    type="button"
                    className={`w-full text-left px-3 py-2 rounded-sm text-base transition-colors flex items-center justify-between ${
                      isAlreadyIn
                        ? 'text-accent bg-accent/10 hover:bg-accent/20'
                        : 'text-muted-foreground hover:text-foreground hover:bg-background/50'
                    }`}
                    onClick={() => {
                      if (isAlreadyIn) {
                        onRemove(c.id, artwork.id)
                      } else {
                        onAdd(c.id, artwork.id)
                      }
                    }}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <Bookmark size={14} className={`shrink-0 ${isAlreadyIn ? 'fill-current' : ''}`} />
                      <span className="truncate">{c.name}</span>
                    </div>
                    {isAlreadyIn && <span className="text-xs font-medium shrink-0 ml-2">Remover</span>}
                  </button>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground mb-3">
            Crie sua primeira coleção abaixo.
          </p>
        )}
        <form onSubmit={handleCreate} className="flex gap-2">
          <input
            type="text"
            value={newColName}
            onChange={(e) => setNewColName(e.target.value)}
            placeholder="Nova coleção…"
            className="flex-1 px-3 py-1.5 rounded-sm border border-border bg-background text-base text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-accent"
          />
          <button
            type="submit"
            disabled={!newColName.trim() || isCreating}
            className="shrink-0 px-3 py-1.5 rounded-sm text-base font-medium bg-accent text-accent-foreground hover:brightness-110 disabled:opacity-40 transition-all"
            aria-label="Criar coleção"
          >
            <Plus size={14} />
          </button>
        </form>
      </div>
    </div>
  )
}
