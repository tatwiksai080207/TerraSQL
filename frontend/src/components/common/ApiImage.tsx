import { useEffect, useState, type ImgHTMLAttributes } from "react";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";

type ApiImageProps = Omit<ImgHTMLAttributes<HTMLImageElement>, "src"> & {
  path: string;
};

export function ApiImage({ path, ...props }: ApiImageProps) {
  const token = useAuthStore((state) => state.token);
  const [image, setImage] = useState<{ path: string; token: typeof token; url: string } | null>(null);

  useEffect(() => {
    const request = new AbortController();
    let url: string | undefined;
    void apiClient.fetchImage(path, request.signal).then((blob) => {
      if (request.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setImage({ path, token, url });
    }).catch(() => {
      if (!request.signal.aborted) setImage(null);
    });
    return () => {
      request.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, token]);

  if (image?.path !== path || image.token !== token) return null;
  return <img {...props} src={image.url} />;
}
