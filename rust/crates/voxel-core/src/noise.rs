#[derive(Debug, Clone, Copy)]
pub struct GradientNoise {
    seed: u64,
}

impl GradientNoise {
    #[inline]
    pub const fn new(seed: u64) -> Self {
        Self { seed }
    }

    #[inline]
    fn hash2(&self, x: i32, z: i32) -> u64 {
        let mut h = self.seed ^ ((x as i64 as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15));
        h ^= (z as i64 as u64).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        h = (h ^ (h >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        h = (h ^ (h >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        h ^ (h >> 31)
    }

    #[inline]
    fn hash3(&self, x: i32, y: i32, z: i32) -> u64 {
        let mut h = self.seed ^ ((x as i64 as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15));
        h ^= (y as i64 as u64).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        h ^= (z as i64 as u64).wrapping_mul(0x94D0_49BB_1331_11EB);
        h = (h ^ (h >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        h = (h ^ (h >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        h ^ (h >> 31)
    }

    #[inline]
    fn fade(t: f64) -> f64 {
        t * t * t * (t * (t * 6.0 - 15.0) + 10.0)
    }

    #[inline]
    fn lerp(a: f64, b: f64, t: f64) -> f64 {
        a + t * (b - a)
    }

    #[inline]
    fn grad2(hash: u64, x: f64, z: f64) -> f64 {
        match hash & 7 {
            0 => x + z,
            1 => -x + z,
            2 => x - z,
            3 => -x - z,
            4 => x,
            5 => -x,
            6 => z,
            _ => -z,
        }
    }

    #[inline]
    fn grad3(hash: u64, x: f64, y: f64, z: f64) -> f64 {
        match hash & 15 {
            0 => x + y,
            1 => -x + y,
            2 => x - y,
            3 => -x - y,
            4 => x + z,
            5 => -x + z,
            6 => x - z,
            7 => -x - z,
            8 => y + z,
            9 => -y + z,
            10 => y - z,
            11 => -y - z,
            12 => y + x,
            13 => -y + z,
            14 => y - x,
            _ => -y - z,
        }
    }

    pub fn noise2d(&self, x: f64, z: f64) -> f64 {
        let xi = x.floor() as i32;
        let zi = z.floor() as i32;
        let xf = x - (xi as f64);
        let zf = z - (zi as f64);

        let u = Self::fade(xf);
        let v = Self::fade(zf);

        let g00 = Self::grad2(self.hash2(xi, zi), xf, zf);
        let g10 = Self::grad2(self.hash2(xi + 1, zi), xf - 1.0, zf);
        let g01 = Self::grad2(self.hash2(xi, zi + 1), xf, zf - 1.0);
        let g11 = Self::grad2(self.hash2(xi + 1, zi + 1), xf - 1.0, zf - 1.0);

        let x1 = Self::lerp(g00, g10, u);
        let x2 = Self::lerp(g01, g11, u);
        Self::lerp(x1, x2, v)
    }

    pub fn noise3d(&self, x: f64, y: f64, z: f64) -> f64 {
        let xi = x.floor() as i32;
        let yi = y.floor() as i32;
        let zi = z.floor() as i32;
        let xf = x - (xi as f64);
        let yf = y - (yi as f64);
        let zf = z - (zi as f64);

        let u = Self::fade(xf);
        let v = Self::fade(yf);
        let w = Self::fade(zf);

        let g000 = Self::grad3(self.hash3(xi, yi, zi), xf, yf, zf);
        let g100 = Self::grad3(self.hash3(xi + 1, yi, zi), xf - 1.0, yf, zf);
        let g010 = Self::grad3(self.hash3(xi, yi + 1, zi), xf, yf - 1.0, zf);
        let g110 = Self::grad3(self.hash3(xi + 1, yi + 1, zi), xf - 1.0, yf - 1.0, zf);
        let g001 = Self::grad3(self.hash3(xi, yi, zi + 1), xf, yf, zf - 1.0);
        let g101 = Self::grad3(self.hash3(xi + 1, yi, zi + 1), xf - 1.0, yf, zf - 1.0);
        let g011 = Self::grad3(self.hash3(xi, yi + 1, zi + 1), xf, yf - 1.0, zf - 1.0);
        let g111 = Self::grad3(
            self.hash3(xi + 1, yi + 1, zi + 1),
            xf - 1.0,
            yf - 1.0,
            zf - 1.0,
        );

        let x00 = Self::lerp(g000, g100, u);
        let x10 = Self::lerp(g010, g110, u);
        let x01 = Self::lerp(g001, g101, u);
        let x11 = Self::lerp(g011, g111, u);

        let y0 = Self::lerp(x00, x10, v);
        let y1 = Self::lerp(x01, x11, v);
        Self::lerp(y0, y1, w)
    }

    pub fn fbm2d(&self, x: f64, z: f64, octaves: u32, lacunarity: f64, gain: f64) -> f64 {
        let mut sum = 0.0;
        let mut amp = 1.0;
        let mut freq = 1.0;
        let mut norm = 0.0;
        for _ in 0..octaves {
            sum += amp * self.noise2d(x * freq, z * freq);
            norm += amp;
            amp *= gain;
            freq *= lacunarity;
        }
        if norm > 0.0 {
            sum / norm
        } else {
            0.0
        }
    }

    pub fn fbm3d(&self, x: f64, y: f64, z: f64, octaves: u32, lacunarity: f64, gain: f64) -> f64 {
        let mut sum = 0.0;
        let mut amp = 1.0;
        let mut freq = 1.0;
        let mut norm = 0.0;
        for _ in 0..octaves {
            sum += amp * self.noise3d(x * freq, y * freq, z * freq);
            norm += amp;
            amp *= gain;
            freq *= lacunarity;
        }
        if norm > 0.0 {
            sum / norm
        } else {
            0.0
        }
    }
}
