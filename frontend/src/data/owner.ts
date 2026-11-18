// Perfil del dueño (router /owner-profile): cómo te llamás. Los modelos lo reciben en cada lectura
// para saber cuál de los nombres de un mensaje sos vos.

import { apiGet, apiPut } from "@/lib/api"

export interface OwnerProfile {
  /** Del más usado al menos: nombre, apodos, nombre completo. */
  names: string[]
  /** Unas líneas libres que ayudan a interpretar (a qué te dedicás, con quién trabajás). */
  about: string
}

export async function fetchOwnerProfile(): Promise<OwnerProfile> {
  return apiGet<OwnerProfile>("/owner-profile")
}

export async function saveOwnerProfile(profile: OwnerProfile): Promise<OwnerProfile> {
  return apiPut<OwnerProfile>("/owner-profile", profile)
}
