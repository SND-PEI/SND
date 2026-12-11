export async function downloadConfigGeneration(generationId) {
    const token = sessionStorage.getItem('snd_access_token')

    const response = await fetch(
        `/api/config-generations/${generationId}/download`,
        {
            headers: {
                ...token ? { Authorization: `Bearer ${token}` } : {},
            },
        }
    )

    if (!response.ok) {
        const error = new Error(`Download: ${response.status}`)
        error.status = response.status
        throw error
    }

    return response.blob()
}